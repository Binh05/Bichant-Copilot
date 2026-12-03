from dataclasses import replace
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import open_case, require_state
from app.features.casework.application.runtime import Runtime
from app.features.casework.domain.case_policy import UPLOAD_STATES, status_after_change


async def delete_evidence(runtime: Runtime, case_id: UUID, token: str, evidence_id: UUID) -> None:
    async with runtime.transaction() as repos:
        now = runtime.now()
        case = await open_case(repos, case_id, token, now)
        require_state(case, UPLOAD_STATES)
        evidence = await repos.evidence.get(case.id, evidence_id)
        if evidence is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        if evidence.storage_key is not None:
            try:
                await runtime.storage.delete(evidence.storage_key)
            except AppException as exc:
                raise AppException(ErrorCode.STORAGE_DELETE_FAILED) from exc
        await repos.transactions.delete_for_evidence(evidence.id)
        await repos.evidence.delete(evidence.id)
        next_status = status_after_change(case.status)
        if next_status is not case.status:
            await repos.cases.save(replace(case, status=next_status, updated_at=now))
