import logging
from datetime import datetime
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import open_case
from app.features.casework.application.ports import CaseDeletionObserver, Repositories
from app.features.casework.application.runtime import Runtime
from app.features.casework.contracts import CaseDeletion, ExpiredCaseDeletion
from app.platform.storage.base import FileStorage

logger = logging.getLogger("app.casework")
EXPIRY_BATCH_SIZE = 100


async def purge_case(repos: Repositories, storage: FileStorage, case_id: UUID) -> CaseDeletion:
    keys = [
        *await repos.evidence.storage_keys(case_id),
        *await repos.documents.storage_keys(case_id),
    ]
    entity_ids = await repos.entities.linked_entity_ids(case_id)
    failed = False
    for key in keys:
        try:
            await storage.delete(key)
        except AppException:
            failed = True
    if failed:
        raise AppException(ErrorCode.STORAGE_DELETE_FAILED)
    await repos.cases.delete(case_id)
    return CaseDeletion(case_id=case_id, affected_entity_ids=tuple(entity_ids))


async def delete_case(runtime: Runtime, case_id: UUID, token: str) -> CaseDeletion:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        return await purge_case(repos, runtime.storage, case.id)


async def delete_case_and_notify(
    runtime: Runtime,
    observer: CaseDeletionObserver,
    case_id: UUID,
    token: str,
) -> None:
    deletion = await delete_case(runtime, case_id, token)
    await observer(deletion.affected_entity_ids)


async def delete_expired_cases(runtime: Runtime, limit: int = EXPIRY_BATCH_SIZE) -> ExpiredCaseDeletion:
    cutoff = runtime.now()
    limit = max(limit, 1)
    cursor: tuple[datetime, UUID] | None = None
    deleted = 0
    failed = 0
    affected: dict[UUID, None] = {}
    while True:
        async with runtime.transaction() as repos:
            page = await repos.cases.expired_page(cutoff, limit, cursor)
        for _, case_id in page:
            try:
                async with runtime.transaction() as repos:
                    stored = await repos.cases.load(case_id, lock=True)
                    if stored is None or stored.case.expires_at > runtime.now():
                        continue
                    result = await purge_case(repos, runtime.storage, case_id)
            except AppException as exc:
                failed += 1
                logger.error("Expired case deletion failed", extra={"error_code": exc.code.value})
                continue
            deleted += 1
            affected.update(dict.fromkeys(result.affected_entity_ids))
        if len(page) < limit:
            break
        cursor = page[-1]
    return ExpiredCaseDeletion(
        deleted_count=deleted,
        failed_count=failed,
        affected_entity_ids=tuple(affected),
    )
