import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from app.core.db_errors import database_connection_boundary
from app.core.exceptions import AppException

logger = logging.getLogger("app.scheduler")


@dataclass(frozen=True, slots=True)
class PeriodicJob:
    name: str
    run: Callable[[], Awaitable[int]]


async def run_jobs_once(jobs: Sequence[PeriodicJob]) -> dict[str, int]:
    results: dict[str, int] = {}
    for job in jobs:
        try:
            async with database_connection_boundary():
                results[job.name] = await job.run()
        except AppException as exc:
            results[job.name] = 0
            logger.error(
                "Periodic job failed",
                extra={"job": job.name, "error_code": exc.code.value},
            )
    return results


async def run_jobs_forever(
    jobs: Sequence[PeriodicJob],
    interval_seconds: float,
    stop: asyncio.Event,
) -> None:
    while not stop.is_set():
        results = await run_jobs_once(jobs)
        logger.info("Periodic jobs finished", extra={"processed": sum(results.values())})
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue
