from uuid import UUID

from app.features.casework.application.access import open_case
from app.features.casework.application.ports import Repositories
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import CaseDetail, CaseProgress
from app.features.casework.domain.case_policy import allowed_actions
from app.features.casework.domain.gaps import confirmation_blockers
from app.features.casework.domain.records import Case
from app.features.casework.domain.states import (
    EvidenceType,
    FieldStatus,
    QuestionStatus,
)

_UNRESOLVED_FIELD_STATES = frozenset({FieldStatus.EXTRACTED, FieldStatus.CONFLICT})


async def build_case_detail(repos: Repositories, case: Case) -> CaseDetail:
    evidence = await repos.evidence.list(case.id)
    fields = await repos.fields.list(case.id)
    questions = await repos.questions.list(case.id)
    documents = await repos.documents.list(case.id)
    progress = CaseProgress(
        image_count=sum(1 for item in evidence if item.evidence_type is EvidenceType.IMAGE),
        text_evidence_count=sum(1 for item in evidence if item.evidence_type is EvidenceType.TEXT),
        pending_field_count=sum(1 for item in fields if item.status in _UNRESOLVED_FIELD_STATES),
        pending_question_count=sum(1 for item in questions if item.status is QuestionStatus.PENDING),
        document_count=len(documents),
    )
    return CaseDetail(
        id=case.id,
        status=case.status.value,
        reporter_role=case.reporter_role.value,
        incident_summary=case.incident_summary,
        incident_at=case.incident_at,
        urgent_score=case.urgent_score,
        progress=progress,
        expires_at=case.expires_at,
        allowed_actions=allowed_actions(
            case.status,
            has_evidence=bool(evidence),
            can_confirm=not confirmation_blockers(fields, questions),
        ),
    )


async def read_case(runtime: Runtime, case_id: UUID, token: str) -> CaseDetail:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        return await build_case_detail(repos, case)


async def ensure_case_access(runtime: Runtime, case_id: UUID, token: str) -> None:
    async with runtime.transaction() as repos:
        await open_case(repos, case_id, token, runtime.now(), lock=False)
