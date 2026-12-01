"""Review giai đoạn 2: trần ngày phải áp cho mọi tiến trình dùng chung một file log, và timeout vẫn bị tính tiền."""

import pytest

from giovang_agent.llm import Budget, BudgetExceeded, FakeClient, LLMTimeout, Usage, get_model, metered_converse
from giovang_agent.llm import content
from giovang_agent.llm.structured import build_request


def _spend(budget: Budget, usd: float, case: str = "c-1") -> None:
    reservation = budget.reserve(case_id=case, purpose="reader", model="claude-sonnet-5.5", estimate_usd=0.0)
    budget.record(reservation, usage=Usage(), cost_usd=usd, latency_ms=1, outcome="ok")


def test_daily_cap_is_shared_by_processes_using_one_log(tmp_path):
    log = tmp_path / "usage.jsonl"
    workers = [Budget(daily_usd=1.0, max_calls_per_case=100, log_path=log) for _ in range(4)]
    spent = 0.0
    for _ in range(10):
        for worker in workers:
            try:
                _spend(worker, 0.1)
                spent += 0.1
            except BudgetExceeded:
                pass
    assert spent == pytest.approx(1.0)
    assert all(w.spent_today() == pytest.approx(1.0) for w in workers)


def test_own_spending_is_not_counted_twice(tmp_path):
    budget = Budget(daily_usd=1.0, log_path=tmp_path / "usage.jsonl")
    _spend(budget, 0.3)
    _spend(budget, 0.2)
    assert budget.spent_today() == pytest.approx(0.5)
    assert Budget(daily_usd=1.0, log_path=tmp_path / "usage.jsonl").spent_today() == pytest.approx(0.5)


def test_timeout_is_charged_at_the_reserved_amount(tmp_path, monkeypatch):
    monkeypatch.setenv("GIOVANG_MODEL_ID_CLAUDE_SONNET_5_5", "test-sonnet")
    spec = get_model("claude-sonnet-5.5")
    budget = Budget(daily_usd=1.0, log_path=tmp_path / "usage.jsonl")
    request = build_request(spec, system="x", messages=[content.user("y")], max_tokens=6000)
    with pytest.raises(LLMTimeout):
        metered_converse(FakeClient(LLMTimeout("read timeout")), request, spec=spec, case_id="c-1",
                         purpose="reader", budget=budget)
    assert budget.spent_today() == pytest.approx(6000 * 10.00 / 1_000_000)
