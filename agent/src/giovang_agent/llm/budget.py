"""Ngân sách gọi model: trần tiền mỗi ngày (giờ Việt Nam) và trần số lần gọi mỗi vụ.

- Kiểm trước mỗi lần gọi (`reserve`), ghi tiền thật sau khi gọi (`record`).
- `reserve` giữ chỗ phần output tối đa, nên nhiều luồng gọi cùng lúc không vượt trần quá xa.
- Mỗi lần gọi thành một dòng JSONL. Tổng tiền hôm nay và số lần gọi của từng vụ được nạp lại
  từ file khi khởi động, nên trần vẫn giữ sau khi khởi động lại.
- Dòng log chỉ có số, mã và id do backend sinh. Không bao giờ có prompt hay câu trả lời.
- Một tiến trình, nhiều luồng. Nhiều tiến trình ghi chung một file thì mỗi tiến trình chỉ
  biết phần tiền của mình kể từ lúc khởi động.
"""

import logging
import os
import threading
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError

from ..schemas import VN_TZ, EntityId
from .client import LLMConfigError, LLMError, Usage

logger = logging.getLogger(__name__)

ENV_DAILY_BUDGET = "GIOVANG_DAILY_BUDGET_USD"
ENV_MAX_CALLS_PER_CASE = "GIOVANG_MAX_CALLS_PER_CASE"
ENV_USAGE_LOG = "GIOVANG_USAGE_LOG"
DEFAULT_DAILY_BUDGET_USD = 1.0
DEFAULT_MAX_CALLS_PER_CASE = 40  # một vụ trọn vẹn (đọc, 3 câu hỏi, kể lại, tường trình) đo thật hết 22-23 lần
DEFAULT_USAGE_LOG = Path(__file__).resolve().parents[3] / ".usage" / "usage.jsonl"  # agent/.usage/

# Mã ngắn: chặn việc vô tình ghi nội dung vào log.
Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
ModelAlias = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:/-]{1,128}$")]


class BudgetExceeded(LLMError):
    """Hết ngân sách: tắt model, chuyển nhập tay."""

    code = "budget"

    def __init__(self, message: str, *, reason: Literal["daily", "case"]) -> None:
        super().__init__(message)
        self.reason = reason


class UsageRecord(BaseModel):
    """Một dòng trong file log."""

    ts: AwareDatetime
    case_id: EntityId | None = None
    purpose: Code  # "reader", "narrative", "agent", "checker"...
    model: ModelAlias
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cache_read_input_tokens: int = Field(default=0, ge=0)
    cache_write_input_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    outcome: Code  # "ok" hoặc `LLMError.code`


class Reservation(BaseModel):
    id: str
    case_id: EntityId | None
    purpose: Code
    model: ModelAlias
    estimate_usd: float = Field(ge=0)


def _vn_now() -> datetime:
    return datetime.now(VN_TZ)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise LLMConfigError(f"{name} không phải số") from exc
    if value < 0:
        raise LLMConfigError(f"{name} không được âm")
    return value


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise LLMConfigError(f"{name} không phải số nguyên") from exc
    if value < 0:
        raise LLMConfigError(f"{name} không được âm")
    return value


class Budget:
    """An toàn với nhiều luồng. Tham số để `None` thì đọc từ biến môi trường."""

    def __init__(
        self,
        *,
        daily_usd: float | None = None,
        max_calls_per_case: int | None = None,
        log_path: str | Path | None = None,
        now: Callable[[], datetime] = _vn_now,
    ) -> None:
        self.daily_usd = daily_usd if daily_usd is not None else _env_float(ENV_DAILY_BUDGET, DEFAULT_DAILY_BUDGET_USD)
        self.max_calls_per_case = (
            max_calls_per_case
            if max_calls_per_case is not None
            else _env_int(ENV_MAX_CALLS_PER_CASE, DEFAULT_MAX_CALLS_PER_CASE)
        )
        if self.daily_usd < 0 or self.max_calls_per_case < 0:
            raise LLMConfigError("trần ngân sách không được âm")
        self.log_path = Path(log_path or os.environ.get(ENV_USAGE_LOG) or DEFAULT_USAGE_LOG)
        self._now = now
        self._lock = threading.Lock()
        self._day: date = self._today()
        self._spent = 0.0
        self._reserved: dict[str, float] = {}
        self._case_calls: Counter[str] = Counter()
        self._reload()

    # -- trạng thái --------------------------------------------------------

    def _today(self) -> date:
        return self._now().astimezone(VN_TZ).date()

    def _roll_day(self) -> None:
        today = self._today()
        if today != self._day:
            self._day = today
            self._spent = 0.0
            self._case_calls.clear()  # trần mỗi vụ cũng tính theo ngày

    def spent_today(self) -> float:
        with self._lock:
            self._roll_day()
            return round(self._spent, 8)

    def remaining_today(self) -> float:
        with self._lock:
            self._roll_day()
            return max(0.0, round(self.daily_usd - self._spent - sum(self._reserved.values()), 8))

    def calls_for_case(self, case_id: str) -> int:
        with self._lock:
            return self._case_calls[case_id]

    # -- trước và sau mỗi lần gọi -----------------------------------------

    def reserve(self, *, case_id: str | None, purpose: str, model: str, estimate_usd: float = 0.0) -> Reservation:
        """Kiểm trần và giữ chỗ. Lần gọi được tính vào trần của vụ ngay cả khi lỗi sau đó."""
        reservation = Reservation(
            id=uuid4().hex, case_id=case_id, purpose=purpose, model=model, estimate_usd=max(0.0, estimate_usd)
        )
        with self._lock:
            self._roll_day()
            self._sync()
            committed = self._spent + sum(self._reserved.values())
            # Làm tròn để cộng số thực (0,1 × 10 = 0,9999…) không cho lọt thêm một lần gọi.
            if round(self._spent, 8) >= self.daily_usd or round(committed + reservation.estimate_usd, 8) > self.daily_usd:
                raise BudgetExceeded(
                    f"hết ngân sách ngày: đã dùng {self._spent:.4f}/{self.daily_usd:.2f} USD", reason="daily"
                )
            if case_id is not None and self._case_calls[case_id] >= self.max_calls_per_case:
                raise BudgetExceeded(f"vụ đã gọi model {self.max_calls_per_case} lần", reason="case")
            if case_id is not None:
                self._case_calls[case_id] += 1
            self._reserved[reservation.id] = reservation.estimate_usd
        return reservation

    def record(
        self,
        reservation: Reservation,
        *,
        usage: Usage | None,
        cost_usd: float,
        latency_ms: int,
        outcome: str,
    ) -> UsageRecord:
        usage = usage or Usage()
        entry = UsageRecord(
            ts=self._now().astimezone(VN_TZ),
            case_id=reservation.case_id,
            purpose=reservation.purpose,
            model=reservation.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_input_tokens=usage.cache_read_input_tokens,
            cache_write_input_tokens=usage.cache_write_input_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            outcome=outcome,
        )
        with self._lock:
            self._reserved.pop(reservation.id, None)
            self._roll_day()
            if self._append(entry):
                self._sync()  # tiền của chính lần gọi này được cộng khi đọc lại dòng vừa ghi
            elif entry.ts.date() == self._day:
                self._spent += entry.cost_usd
        return entry

    # -- file log ------------------------------------------------------------
    # File log là nguồn sự thật chung: nhiều tiến trình cùng ghi một file thì mỗi lần giữ chỗ
    # đều đọc thêm các dòng mới, nên trần ngày áp cho tổng của mọi tiến trình. Đặt file trên ổ
    # bền để khởi động lại không làm mất số tiền đã dùng trong ngày.

    def _append(self, entry: UsageRecord) -> bool:
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(entry.model_dump_json() + "\n")
            return True
        except OSError as exc:  # không làm hỏng lần gọi đã trả tiền; tiền vẫn được tính trong bộ nhớ
            logger.warning("không ghi được log chi phí: %s", type(exc).__name__)
            return False

    def _read_new_lines(self) -> list[UsageRecord]:
        entries: list[UsageRecord] = []
        try:
            with self.log_path.open("rb") as f:
                f.seek(self._offset)
                chunk = f.read()
        except FileNotFoundError:
            return entries
        except OSError as exc:
            logger.warning("không đọc được log chi phí: %s", type(exc).__name__)
            return entries
        end = chunk.rfind(b"\n") + 1  # dòng cuối có thể đang được tiến trình khác ghi dở
        self._offset += end
        bad = 0
        for line in chunk[:end].splitlines():
            if not line.strip():
                continue
            try:
                entries.append(UsageRecord.model_validate_json(line))
            except ValidationError:
                bad += 1
        if bad:
            logger.warning("bỏ qua %d dòng log chi phí hỏng", bad)
        return entries

    def _sync(self) -> None:
        for entry in self._read_new_lines():
            if entry.ts.astimezone(VN_TZ).date() == self._day:
                self._spent += entry.cost_usd

    def _reload(self) -> None:
        self._offset = 0
        for entry in self._read_new_lines():
            if entry.ts.astimezone(VN_TZ).date() == self._day:
                self._spent += entry.cost_usd
                if entry.case_id is not None:
                    self._case_calls[entry.case_id] += 1


_default: Budget | None = None
_default_lock = threading.Lock()


def default_budget() -> Budget:
    """Ngân sách dùng chung cho cả tiến trình, tạo lần đầu từ biến môi trường."""
    global _default
    with _default_lock:
        if _default is None:
            _default = Budget()
        return _default


def reset_default_budget() -> None:
    """Cho test: lần gọi `default_budget()` sau sẽ đọc lại biến môi trường và file log."""
    global _default
    with _default_lock:
        _default = None
