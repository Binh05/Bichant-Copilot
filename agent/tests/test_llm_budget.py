"""Ngân sách: trần ngày, trần mỗi vụ, file log, nạp lại sau khởi động."""

import json
import threading
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from giovang_agent.llm import Budget, BudgetExceeded, LLMConfigError, LLMError, Usage
from giovang_agent.llm.budget import default_budget, reset_default_budget
from giovang_agent.schemas import VN_TZ


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock(datetime(2026, 11, 29, 10, 0, tzinfo=VN_TZ))


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "nested" / "dir" / "usage.jsonl"


def spend(budget: Budget, cost: float, *, case_id: str | None = "case-1", outcome: str = "ok") -> None:
    r = budget.reserve(case_id=case_id, purpose="reader", model="claude-sonnet-4.6")
    budget.record(r, usage=Usage(input_tokens=10, output_tokens=5), cost_usd=cost, latency_ms=12, outcome=outcome)


def test_daily_cap(log_path, clock):
    budget = Budget(daily_usd=0.10, max_calls_per_case=100, log_path=log_path, now=clock)
    spend(budget, 0.06)
    spend(budget, 0.05)  # vượt trần sau lần gọi này: được phép vì kiểm trước khi gọi
    assert budget.spent_today() == pytest.approx(0.11)
    with pytest.raises(BudgetExceeded) as info:
        budget.reserve(case_id="case-2", purpose="agent", model="claude-sonnet-4.6")
    assert info.value.reason == "daily"
    assert isinstance(info.value, LLMError)  # người gọi chỉ cần bắt LLMError


def test_reservation_blocks_call_that_could_exceed(log_path, clock):
    budget = Budget(daily_usd=1.0, log_path=log_path, now=clock)
    spend(budget, 0.95)
    with pytest.raises(BudgetExceeded):
        budget.reserve(case_id="case-2", purpose="agent", model="m", estimate_usd=0.10)
    held = budget.reserve(case_id="case-2", purpose="agent", model="m", estimate_usd=0.04)
    assert budget.remaining_today() == pytest.approx(0.01)
    with pytest.raises(BudgetExceeded):  # chỗ giữ của lần gọi đang chạy cũng được tính
        budget.reserve(case_id="case-3", purpose="agent", model="m", estimate_usd=0.02)
    budget.record(held, usage=None, cost_usd=0.01, latency_ms=1, outcome="ok")
    assert budget.remaining_today() == pytest.approx(0.04)


def test_per_case_cap_counts_failed_calls(log_path, clock):
    budget = Budget(daily_usd=10, max_calls_per_case=2, log_path=log_path, now=clock)
    spend(budget, 0.01)
    spend(budget, 0.0, outcome="throttled")
    with pytest.raises(BudgetExceeded) as info:
        budget.reserve(case_id="case-1", purpose="agent", model="m")
    assert info.value.reason == "case"
    spend(budget, 0.01, case_id="case-2")  # vụ khác không bị ảnh hưởng
    for _ in range(3):
        spend(budget, 0.0, case_id=None)  # gọi không gắn vụ: chỉ chịu trần ngày
    assert budget.calls_for_case("case-1") == 2


def test_log_lines_hold_only_numbers_and_codes(log_path, clock):
    budget = Budget(daily_usd=1, log_path=log_path, now=clock)
    spend(budget, 0.0123)
    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert set(row) == {
        "ts", "case_id", "purpose", "model", "input_tokens", "output_tokens", "cache_read_input_tokens",
        "cache_write_input_tokens", "cost_usd", "latency_ms", "outcome",
    }
    assert row["ts"].endswith("+07:00")
    assert (row["case_id"], row["purpose"], row["model"], row["cost_usd"]) == ("case-1", "reader", "claude-sonnet-4.6", 0.0123)


def test_free_text_cannot_reach_the_log(log_path, clock):
    budget = Budget(daily_usd=1, log_path=log_path, now=clock)
    with pytest.raises(ValidationError):
        budget.reserve(case_id="case-1", purpose="Chị Lan chuyển 5 triệu", model="m")
    with pytest.raises(ValidationError):
        budget.reserve(case_id="Nguyễn Thị Lan 0987654321", purpose="reader", model="m")
    assert not log_path.exists()


def test_reload_across_instances(log_path, clock):
    first = Budget(daily_usd=1, max_calls_per_case=3, log_path=log_path, now=clock)
    clock.now -= timedelta(days=1)
    spend(first, 0.50)  # hôm qua: không tính vào tiền hay số lần gọi của hôm nay
    clock.now += timedelta(days=1)
    spend(first, 0.20)
    spend(first, 0.10, case_id="case-2")
    with log_path.open("a", encoding="utf-8") as f:
        f.write("dòng hỏng\n{}\n")

    second = Budget(daily_usd=1, max_calls_per_case=3, log_path=log_path, now=clock)
    assert second.spent_today() == pytest.approx(0.30)
    assert second.calls_for_case("case-1") == 1
    assert second.calls_for_case("case-2") == 1


def test_reload_uses_vietnam_day(log_path):
    # 23:30 UTC ngày 28 là 06:30 ngày 29 giờ Việt Nam.
    utc_clock = Clock(datetime.fromisoformat("2026-11-28T23:30:00+00:00"))
    spend(Budget(daily_usd=1, log_path=log_path, now=utc_clock), 0.25)
    vn_clock = Clock(datetime(2026, 11, 29, 20, 0, tzinfo=VN_TZ))
    assert Budget(daily_usd=1, log_path=log_path, now=vn_clock).spent_today() == pytest.approx(0.25)


def test_day_rollover_resets_spend(log_path, clock):
    budget = Budget(daily_usd=0.1, log_path=log_path, now=clock)
    spend(budget, 0.2)
    with pytest.raises(BudgetExceeded):
        budget.reserve(case_id="case-2", purpose="agent", model="m")
    clock.now = clock.now.replace(hour=23, minute=59) + timedelta(minutes=2)
    assert budget.spent_today() == 0
    budget.reserve(case_id="case-2", purpose="agent", model="m")


def test_concurrent_records_are_counted(log_path, clock):
    budget = Budget(daily_usd=100, max_calls_per_case=10_000, log_path=log_path, now=clock)

    def worker() -> None:
        for _ in range(50):
            spend(budget, 0.001)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert budget.spent_today() == pytest.approx(0.4)
    assert budget.calls_for_case("case-1") == 400
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 400


def test_concurrent_reserve_never_exceeds_case_cap(log_path, clock):
    budget = Budget(daily_usd=100, max_calls_per_case=5, log_path=log_path, now=clock)
    granted: list[int] = []

    def worker() -> None:
        try:
            budget.reserve(case_id="case-1", purpose="agent", model="m")
            granted.append(1)
        except BudgetExceeded:
            pass

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(granted) == 5


def test_config_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("GIOVANG_DAILY_BUDGET_USD", "0.5")
    monkeypatch.setenv("GIOVANG_MAX_CALLS_PER_CASE", "7")
    monkeypatch.setenv("GIOVANG_USAGE_LOG", str(tmp_path / "env.jsonl"))
    budget = Budget()
    assert (budget.daily_usd, budget.max_calls_per_case, budget.log_path) == (0.5, 7, tmp_path / "env.jsonl")
    monkeypatch.setenv("GIOVANG_DAILY_BUDGET_USD", "một đô")
    with pytest.raises(LLMConfigError):
        Budget()


def test_defaults(monkeypatch):
    for name in ("GIOVANG_DAILY_BUDGET_USD", "GIOVANG_MAX_CALLS_PER_CASE", "GIOVANG_USAGE_LOG"):
        monkeypatch.delenv(name, raising=False)
    budget = Budget(log_path="unused.jsonl")
    assert (budget.daily_usd, budget.max_calls_per_case) == (1.0, 40)
    from giovang_agent.llm.budget import DEFAULT_USAGE_LOG

    assert DEFAULT_USAGE_LOG.parts[-3:] == ("agent", ".usage", "usage.jsonl")


def test_default_budget_is_shared(monkeypatch, tmp_path):
    monkeypatch.setenv("GIOVANG_USAGE_LOG", str(tmp_path / "shared.jsonl"))
    reset_default_budget()
    try:
        assert default_budget() is default_budget()
        assert default_budget().log_path == tmp_path / "shared.jsonl"
    finally:
        reset_default_budget()


def test_case_call_cap_resets_each_day(tmp_path):
    from datetime import datetime, timedelta, timezone

    tz = timezone(timedelta(hours=7))
    day = [datetime(2026, 12, 1, 10, tzinfo=tz)]
    log = tmp_path / "u.jsonl"
    b = Budget(daily_usd=10, max_calls_per_case=1, log_path=log, now=lambda: day[0])
    r = b.reserve(case_id="case-lan", purpose="agent", model="m")
    b.record(r, usage=None, cost_usd=0.0, latency_ms=1, outcome="ok")
    with pytest.raises(BudgetExceeded):
        b.reserve(case_id="case-lan", purpose="agent", model="m")
    day[0] += timedelta(days=1)
    b.reserve(case_id="case-lan", purpose="agent", model="m")  # ngày mới: được gọi lại
    again = Budget(daily_usd=10, max_calls_per_case=1, log_path=log, now=lambda: day[0])
    assert again.calls_for_case("case-lan") == 0  # khởi động lại chỉ đếm lần gọi hôm nay
