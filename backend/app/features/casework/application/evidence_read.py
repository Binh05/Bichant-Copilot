from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import open_case
from app.features.casework.application.mapping import evidence_view
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import EvidenceContent, EvidenceView
from app.features.casework.domain.states import SIGNED_URL_TTL_SECONDS, EvidenceType


async def list_evidence(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    *,
    include_text: bool,
) -> tuple[EvidenceView, ...]:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        evidence = await repos.evidence.list(case.id)
        return tuple(evidence_view(item, include_text=include_text) for item in evidence)


async def read_evidence_content(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    evidence_id: UUID,
) -> EvidenceContent:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        evidence = await repos.evidence.get(case.id, evidence_id)
    if evidence is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    if evidence.evidence_type is EvidenceType.TEXT:
        return EvidenceContent(
            kind="text",
            content_type=evidence.mime_type,
            url=None,
            expires_at=None,
            expires_in_seconds=None,
            text=evidence.content_text,
        )
    if evidence.storage_key is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    access = runtime.storage.signed_access(evidence.storage_key, SIGNED_URL_TTL_SECONDS)
    return EvidenceContent(
        kind="signed_url",
        content_type=evidence.mime_type,
        url=access.url,
        expires_at=access.expires_at,
        expires_in_seconds=access.expires_in_seconds,
        text=None,
    )
