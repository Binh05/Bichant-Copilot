"""Kế hoạch xử lý (F-07).

LLM lập kế hoạch theo dữ kiện của vụ và lời kể (`PlanDraft`). Code chỉ làm ba việc:
1. Bảo đảm vài việc bắt buộc luôn có, kể cả khi model lỗi (R6).
2. Đổi mức gấp LLM chọn thành giờ cụ thể. LLM không tự viết giờ.
3. Lọc nội dung: bỏ số điện thoại, số tài khoản và link do model tự viết, vì một số tổng đài
   sai có thể đưa nạn nhân tới kẻ lừa.

Nội dung việc bắt buộc dựa trên khuyến cáo công khai. Nhóm cần đọc lại trước khi đưa lên.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..schemas import BANK_NAMES, Bank, CaseFacts, Direction, DoubtReason, PlanDraft, PlanItem, Transaction, Urgency
from ._time import GOLDEN_WINDOW, elapsed, require_aware, to_vn, within_golden_window
from .money import compute_damage, format_vnd, is_fully_confirmed, is_in_case
from .timeline import last_outgoing_at

URGENT_AFTER_WINDOW = timedelta(minutes=30)
WITHIN_A_DAY = timedelta(hours=24)
UNKNOWN_BANK = "unknown"
REDACTED = "[đã ẩn]"

_PRIORITY = {Urgency.NOW: 1, Urgency.TODAY: 2, Urgency.LATER: 3}

_UNSAFE_TEXT = re.compile(
    r"https?://\S+|www\.\S+"
    r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|vn|net|org|info|xyz|top|vip|me|io|link|site|online|ly|gl|to|cc|co|app|shop)\b\S*"
    r"|\b1[89]00[\s.-]?\d{3,4}(?:[\s.-]?\d{2,4})?\b"  # tổng đài 1800, 1900
    r"|(?:\+84|\b0)\d[\d .-]{6,}\d|\b\d{6,}\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CoreTask:
    code: str
    title: str  # có thể chứa {bank}
    detail: str
    urgency: Urgency
    per_bank: bool = False


CORE_TASKS: tuple[CoreTask, ...] = (
    CoreTask(
        code="stop_transfers",
        title="Không chuyển thêm bất kỳ khoản nào",
        detail="Dù người kia hứa hoàn tiền hay đòi thêm bất kỳ khoản nào, với bất kỳ lý do gì.",
        urgency=Urgency.NOW,
    ),
    CoreTask(
        code="call_bank_hotline",
        title="Gọi tổng đài {bank}",
        detail="Báo bị lừa đảo, yêu cầu tạm khóa tài khoản hoặc thẻ và tra soát các giao dịch đã chuyển. "
        "Dùng số tổng đài in trên thẻ hoặc trong ứng dụng ngân hàng.",
        urgency=Urgency.NOW,
        per_bank=True,
    ),
    CoreTask(
        code="keep_evidence",
        title="Giữ nguyên tin nhắn, không xóa, không chặn",
        detail="Tin nhắn, lịch sử cuộc gọi, trang cá nhân và đường link của kẻ lừa đều là chứng cứ.",
        urgency=Urgency.NOW,
    ),
    CoreTask(
        code="report_police",
        title="Trình báo cơ quan công an",
        detail="Mang theo đơn trình báo, ảnh chứng cứ và CCCD.",
        urgency=Urgency.TODAY,
    ),
)
# Việc bắt buộc theo tình huống, do code thêm khi điều kiện đúng (không để model tự đoán).
CHECK_REAL_BALANCE = CoreTask(
    code="check_real_balance",
    title="Kiểm tra số dư trong ứng dụng ngân hàng",
    detail="Ảnh biên lai người khác gửi có thể là giả. Chỉ tin số dư và lịch sử giao dịch trong ứng dụng ngân hàng "
    "của bạn, và đừng chuyển thêm tiền theo ảnh đó.",
    urgency=Urgency.NOW,
)
CORE_CODES = frozenset(task.code for task in (*CORE_TASKS, CHECK_REAL_BALANCE))


def case_facts(transactions: Iterable[Transaction], *, now: datetime) -> CaseFacts:
    """Dữ kiện do code tính, đưa cho LLM khi lập kế hoạch."""
    require_aware(now)
    txs = list(transactions)
    outgoing = [tx for tx in txs if is_in_case(tx) and tx.direction.value == Direction.OUT]
    last_out = last_outgoing_at(txs, now=now)
    last_definite_out = last_outgoing_at(txs, now=now, include_unknown_direction=False)
    bait = last_definite_out is not None and any(
        is_in_case(tx)
        and tx.direction.value == Direction.IN
        and tx.occurred_at.value is not None
        and tx.occurred_at.value < last_definite_out
        for tx in txs
    )
    confirmed = compute_damage(txs, confirmed_only=True)
    return CaseFacts(
        minutes_since_last_transfer=int(elapsed(last_out, now).total_seconds() // 60) if last_out else None,
        within_golden_window=within_golden_window(last_out, now),
        transfer_count=len(outgoing),
        recipient_account_count=len({tx.counterparty_account.value for tx in outgoing if tx.counterparty_account.value}),
        own_banks=list(dict.fromkeys(tx.own_bank.value for tx in outgoing if tx.own_bank.value)),
        received_money_before_last_transfer=bait,
        provisional_loss_vnd=compute_damage(txs, confirmed_only=False).net_loss_vnd,
        confirmed_loss_vnd=confirmed.net_loss_vnd if is_fully_confirmed(txs) else None,
    )


def sanitize_text(text: str) -> str:
    return _UNSAFE_TEXT.sub(REDACTED, text).strip()


def _due_at(urgency: Urgency, *, now: datetime, last_out: datetime | None) -> datetime | None:
    if urgency == Urgency.NOW:
        if within_golden_window(last_out, now):
            return to_vn(last_out + GOLDEN_WINDOW)
        return to_vn(now + URGENT_AFTER_WINDOW)
    if urgency == Urgency.TODAY:
        return to_vn(now + WITHIN_A_DAY)
    return None


def _earliest(a: datetime | None, b: datetime | None) -> datetime | None:
    """Hạn đã hiện không bị lùi; chứng cứ mới làm hạn đúng sớm hơn thì kéo sớm lại."""
    if a is None or b is None:
        moment = a or b
    else:
        moment = min(a, b)
    return to_vn(moment) if moment else None


def _own_banks(transactions: list[Transaction]) -> list[str]:
    banks: list[str] = []
    for tx in transactions:
        if not is_in_case(tx) or tx.direction.value != Direction.OUT:
            continue
        bank = tx.own_bank.value
        key = UNKNOWN_BANK if bank in (None, Bank.OTHER) else str(bank)
        if key not in banks:
            banks.append(key)
    return banks or [UNKNOWN_BANK]


def _damage_sentence(transactions: list[Transaction]) -> str:
    if is_fully_confirmed(transactions):
        loss = compute_damage(transactions, confirmed_only=True).net_loss_vnd
        if loss:
            return f" Tổng thiệt hại đã xác nhận: {format_vnd(loss)}."
    loss = compute_damage(transactions, confirmed_only=False).net_loss_vnd
    return f" Thiệt hại tạm tính, chưa xác nhận đủ: {format_vnd(loss)}." if loss else ""


def build_plan(
    transactions: Iterable[Transaction],
    *,
    now: datetime,
    draft: PlanDraft | None = None,
    previous: Iterable[PlanItem] = (),
) -> list[PlanItem]:
    """Việc bắt buộc + việc LLM đề xuất. Không có `draft` (model lỗi) thì chỉ có việc bắt buộc.

    Việc đã đánh dấu xong được giữ nguyên. Hạn đã hiện không bị lùi, nhưng được kéo sớm lại
    nếu chứng cứ mới cho thấy hạn đúng sớm hơn.
    """
    require_aware(now)
    txs = list(transactions)
    last_out = last_outgoing_at(txs, now=now)
    golden = within_golden_window(last_out, now)
    banks = _own_banks(txs)
    previous_by_id = {item.id: item for item in previous}
    raw: list[tuple[str, str, str, str, Urgency, str]] = []  # id, code, title, detail, urgency, source

    for task in CORE_TASKS:
        urgency = Urgency.NOW if task.code == "report_police" and golden else task.urgency
        for bank in banks if task.per_bank else [None]:
            if bank is None or bank == UNKNOWN_BANK:
                label = "ngân hàng của bạn"
            else:
                label = BANK_NAMES.get(Bank(bank), bank)
            detail = task.detail + (_damage_sentence(txs) if task.code == "call_bank_hotline" else "")
            item_id = f"{task.code}:{bank}" if bank else task.code
            raw.append((item_id, task.code, task.title.format(bank=label), detail, urgency, "core"))

    if any(d.reason == DoubtReason.CLAIMED_RECEIPT for tx in txs for d in tx.reader_doubts):
        t = CHECK_REAL_BALANCE
        raw.append((t.code, t.code, t.title, t.detail, t.urgency, "core"))

    seen = {item_id for item_id, *_ in raw}
    for item in draft.items if draft else []:
        if item.code in CORE_CODES:
            continue  # việc bắt buộc đã có, không cho model viết lại
        item_id = f"{item.code}:{item.bank}" if item.bank else item.code
        if item_id in seen:
            continue
        seen.add(item_id)
        raw.append((item_id, item.code, sanitize_text(item.title), sanitize_text(item.detail), item.urgency, "model"))

    items: list[PlanItem] = []
    for item_id, code, title, detail, urgency, source in raw:
        old = previous_by_id.get(item_id)
        if old is None and ":" in item_id and len(banks) == 1:
            old = previous_by_id.get(f"{code}:{UNKNOWN_BANK}")  # mục làm khi chưa biết ngân hàng
        new_due = _due_at(urgency, now=now, last_out=last_out)
        items.append(
            PlanItem(
                id=item_id,
                code=code,
                title=title,
                detail=detail,
                due_at=_earliest(old.due_at, new_due) if old else new_due,
                priority=_PRIORITY[urgency],
                source=source,
                done=old.done if old else False,
            )
        )

    far_future = datetime.max.replace(tzinfo=now.tzinfo)
    order = {item_id: index for index, (item_id, *_) in enumerate(raw)}
    return sorted(items, key=lambda i: (i.done, i.priority, i.due_at or far_future, order[i.id]))
