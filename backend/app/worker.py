import asyncio
import logging
from collections.abc import Sequence
from uuid import UUID

from app.core.config import get_settings
from app.core.db import close_database, get_session_maker
from app.core.idempotency import purge_expired_idempotency
from app.core.logging import configure_logging
from app.features.casework.api import delete_expired_cases, delete_orphan_entities
from app.features.risk_registry.api import (
    RiskFlagCursor,
    RiskReconciliationDto,
    list_risk_flags,
    reconcile_deleted_entities,
)
from app.platform.scheduler.jobs import PeriodicJob, run_jobs_forever

logger = logging.getLogger("app.worker")

FLAG_PAGE_SIZE = 100


async def purge_idempotency_records() -> int:
    async with get_session_maker()() as session, session.begin():
        return await purge_expired_idempotency(session)


async def reconcile_deleted_entity_support(entity_ids: Sequence[UUID]) -> RiskReconciliationDto:
    if not entity_ids:
        return RiskReconciliationDto(revoked_flag_ids=(), orphan_entity_ids=())
    reconciliation = await reconcile_deleted_entities(tuple(entity_ids))
    orphan_deleted_count = 0
    if reconciliation.orphan_entity_ids:
        orphans = await delete_orphan_entities(reconciliation.orphan_entity_ids)
        orphan_deleted_count = orphans.deleted_count
    logger.info(
        "Entity support reconciled",
        extra={
            "entity_count": len(entity_ids),
            "revoked_flag_count": len(reconciliation.revoked_flag_ids),
            "orphan_deleted_count": orphan_deleted_count,
        },
    )
    return reconciliation


async def delete_expired_case_data() -> int:
    outcome = await delete_expired_cases()
    if outcome.failed_count:
        logger.error(
            "Expired case deletion incomplete",
            extra={"failed_count": outcome.failed_count, "deleted_total": outcome.deleted_count},
        )
    await reconcile_deleted_entity_support(outcome.affected_entity_ids)
    return outcome.deleted_count


async def reconcile_approved_flags() -> int:
    entity_ids: list[UUID] = []
    cursor: RiskFlagCursor | None = None
    while True:
        page = await list_risk_flags(status="approved", limit=FLAG_PAGE_SIZE, after=cursor)
        entity_ids.extend(flag.entity_id for flag in page.items)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    reconciliation = await reconcile_deleted_entity_support(entity_ids)
    return len(reconciliation.revoked_flag_ids)


def build_jobs() -> list[PeriodicJob]:
    return [
        PeriodicJob(name="expired_case_cleanup", run=delete_expired_case_data),
        PeriodicJob(name="risk_flag_reconcile", run=reconcile_approved_flags),
        PeriodicJob(name="idempotency_purge", run=purge_idempotency_records),
    ]


async def run_worker() -> None:
    stop = asyncio.Event()
    try:
        await run_jobs_forever(build_jobs(), get_settings().worker_interval_seconds, stop)
    finally:
        await close_database()


def main() -> None:
    configure_logging()
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
