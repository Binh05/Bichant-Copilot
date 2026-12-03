import asyncio
import threading
from pathlib import Path

import pytest
from foundation_support import build_settings
from giovang_agent.llm import RoutingClient

from app.core.request_id import current_request_id
from app.platform.llm import runner
from app.platform.llm.runner import (
    CHECKER_USAGE_LOG_NAME,
    THREAD_NAME_PREFIX,
    checker_budget,
    close_model_executor,
    model_client,
    run_blocking,
)


def test_run_blocking_returns_the_result_from_a_dedicated_model_thread() -> None:
    def work(value: int, *, factor: int) -> tuple[int, str]:
        return value * factor, threading.current_thread().name

    result, thread_name = asyncio.run(run_blocking(work, 3, factor=4))

    assert result == 12
    assert thread_name.startswith(THREAD_NAME_PREFIX)


def test_run_blocking_keeps_the_request_id_context_inside_the_thread() -> None:
    async def scenario() -> str | None:
        current_request_id.set("req_runner_context")
        return await run_blocking(current_request_id.get)

    assert asyncio.run(scenario()) == "req_runner_context"


def test_run_blocking_re_raises_errors_from_the_thread() -> None:
    def fail() -> None:
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        asyncio.run(run_blocking(fail))


def test_closed_executor_is_recreated_on_the_next_call() -> None:
    asyncio.run(run_blocking(int))
    close_model_executor()

    assert asyncio.run(run_blocking(int, "7")) == 7


def test_model_client_without_api_key_is_still_built_lazily() -> None:
    assert isinstance(model_client(30.0), RoutingClient)
    assert isinstance(runner.reader_client(), RoutingClient)
    assert isinstance(runner.checker_client(), RoutingClient)
    assert isinstance(runner.agent_client(), RoutingClient)


def test_checker_budget_uses_its_own_cap_and_usage_log(
    monkeypatch: pytest.MonkeyPatch,
    isolated_model_usage: Path,
) -> None:
    monkeypatch.setattr(runner, "get_settings", lambda: build_settings(scam_check_daily_budget_usd=0.25))
    checker_budget.cache_clear()

    budget = checker_budget()

    assert budget.daily_usd == 0.25
    assert budget.log_path == isolated_model_usage.with_name(CHECKER_USAGE_LOG_NAME)
    assert checker_budget() is budget
