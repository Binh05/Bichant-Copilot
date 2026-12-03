import asyncio
import logging

import pytest

from app.core.exceptions import AppException, ErrorCode
from app.platform.scheduler.jobs import PeriodicJob, run_jobs_forever, run_jobs_once
from app.worker import build_jobs


def test_jobs_run_in_order_and_report_counts() -> None:
    order: list[str] = []

    async def first() -> int:
        order.append("first")
        return 3

    async def second() -> int:
        order.append("second")
        return 0

    results = asyncio.run(run_jobs_once([PeriodicJob("first", first), PeriodicJob("second", second)]))
    assert results == {"first": 3, "second": 0}
    assert order == ["first", "second"]


def test_standard_failure_is_logged_without_details_and_does_not_stop_other_jobs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def failing() -> int:
        raise AppException(code=ErrorCode.STORAGE_DELETE_FAILED)

    async def healthy() -> int:
        return 2

    with caplog.at_level(logging.ERROR, logger="app.scheduler"):
        results = asyncio.run(
            run_jobs_once([PeriodicJob("expiry", failing), PeriodicJob("purge", healthy)])
        )
    assert results == {"expiry": 0, "purge": 2}
    assert caplog.records[-1].error_code == "STORAGE_DELETE_FAILED"
    assert caplog.records[-1].job == "expiry"


def test_unexpected_exception_is_not_swallowed() -> None:
    async def broken() -> int:
        raise RuntimeError("unexpected")

    with pytest.raises(RuntimeError):
        asyncio.run(run_jobs_once([PeriodicJob("broken", broken)]))


def test_forever_loop_repeats_until_stop_event_is_set() -> None:
    runs: list[int] = []

    async def scenario() -> None:
        stop = asyncio.Event()

        async def counted() -> int:
            runs.append(1)
            if len(runs) == 3:
                stop.set()
            return 1

        await asyncio.wait_for(
            run_jobs_forever([PeriodicJob("counted", counted)], 0.01, stop),
            timeout=5,
        )

    asyncio.run(scenario())
    assert len(runs) == 3


def test_worker_registers_direct_jobs_without_queue() -> None:
    assert [job.name for job in build_jobs()] == [
        "expired_case_cleanup",
        "risk_flag_reconcile",
        "idempotency_purge",
    ]
