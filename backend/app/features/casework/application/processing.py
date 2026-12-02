from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import open_case, require_state
from app.features.casework.application.commands import IdempotencyContext
from app.features.casework.application.extraction_mapping import (
    ExtractionDrafts,
    from_text,
    from_vision,
)
from app.features.casework.application.idempotent import (
    claim_key,
    replayed,
    run_idempotent,
)
from app.features.casework.application.mapping import evidence_view
from app.features.casework.application.ports import Repositories
from app.features.casework.application.review_state import refresh_review_state
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import EvidenceView, ProcessingResult
from app.features.casework.domain.case_policy import PROCESS_STATES
from app.features.casework.domain.gaps import value_signature
from app.features.casework.domain.records import (
    Case,
    Evidence,
    ExtractedField,
    Transaction,
)
from app.features.casework.domain.states import (
    CaseStatus,
    EvidenceType,
    FieldStatus,
    ProcessingStatus,
    QuestionStatus,
)

PERMANENT_FAILURES = frozenset(
    {ErrorCode.FIELD_VALUE_INVALID, ErrorCode.UNSUPPORTED_MEDIA_TYPE, ErrorCode.FILE_TOO_LARGE}
)

EvidenceSnapshot = tuple[UUID, bytes, str | None, ProcessingStatus]


class EvidenceFailed(Exception):
    def __init__(self, evidence_id: UUID, error: AppException) -> None:
        super().__init__(error.code.value)
        self.evidence_id = evidence_id
        self.error = error


@dataclass(frozen=True, slots=True)
class ProcessingPlan:
    targets: tuple[Evidence, ...]
    replay: ProcessingResult | None = None


def _snapshot(evidence: Evidence) -> EvidenceSnapshot:
    return evidence.id, evidence.sha256, evidence.storage_key, evidence.processing_status


def _same_evidence(planned: Sequence[Evidence], current: Sequence[Evidence]) -> bool:
    return frozenset(map(_snapshot, planned)) == frozenset(map(_snapshot, current))


def _pending(evidence: Sequence[Evidence]) -> list[Evidence]:
    return [item for item in evidence if item.processing_status is ProcessingStatus.PENDING]


def _field_identity(field_key: str, raw_value: object) -> tuple[str, str]:
    return field_key, value_signature(field_key, raw_value)


def _transaction_identity(transaction: Transaction) -> tuple[object, ...]:
    return (
        transaction.direction,
        transaction.amount_vnd,
        transaction.occurred_at,
        transaction.transaction_code or "",
    )


async def _extract(runtime: Runtime, evidence: Evidence) -> ExtractionDrafts:
    if evidence.evidence_type is EvidenceType.TEXT:
        return from_text(evidence.content_text or "")
    if evidence.storage_key is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    data = await runtime.storage.read(evidence.storage_key)
    extraction = await runtime.vision.read(data, evidence.mime_type)
    return from_vision(extraction)


async def _extract_all(runtime: Runtime, targets: Sequence[Evidence]) -> dict[UUID, ExtractionDrafts]:
    drafts: dict[UUID, ExtractionDrafts] = {}
    for evidence in targets:
        try:
            drafts[evidence.id] = await _extract(runtime, evidence)
        except AppException as exc:
            raise EvidenceFailed(evidence.id, exc) from exc
    return drafts


async def _run_extraction(
    runtime: Runtime,
    repos: Repositories,
    case: Case,
    targets: Sequence[Evidence],
    drafts_by_evidence: Mapping[UUID, ExtractionDrafts],
) -> Case:
    now = runtime.now()
    seen_fields = {
        _field_identity(item.field_key, item.raw_value) for item in await repos.fields.list(case.id)
    }
    seen_transactions = {
        _transaction_identity(item) for item in await repos.transactions.list(case.id)
    }
    for evidence in targets:
        drafts = drafts_by_evidence[evidence.id]
        new_fields: list[ExtractedField] = []
        for draft in drafts.fields:
            identity = _field_identity(draft.field_key, draft.raw_value)
            if identity in seen_fields:
                continue
            seen_fields.add(identity)
            new_fields.append(
                ExtractedField(
                    id=runtime.new_id(),
                    case_id=case.id,
                    evidence_id=evidence.id,
                    field_key=draft.field_key,
                    raw_value=draft.raw_value,
                    confidence=draft.confidence,
                    status=FieldStatus.EXTRACTED,
                    confirmed_value=None,
                    confirmed_at=None,
                    created_at=now,
                    updated_at=now,
                    version=1,
                )
            )
        new_transactions: list[Transaction] = []
        for draft in drafts.transactions:
            candidate = Transaction(
                id=runtime.new_id(),
                case_id=case.id,
                evidence_id=evidence.id,
                counterparty_entity_id=None,
                direction=draft.direction,
                amount_vnd=draft.amount_vnd,
                occurred_at=draft.occurred_at,
                transaction_code=draft.transaction_code,
                bank_name=draft.bank_name,
                counterparty_name=draft.counterparty_name,
                is_confirmed=False,
                created_at=now,
                updated_at=now,
                version=1,
            )
            identity = _transaction_identity(candidate)
            if identity not in seen_transactions:
                seen_transactions.add(identity)
                new_transactions.append(candidate)
        await repos.fields.add_many(new_fields)
        await repos.transactions.add_many(new_transactions)
        await repos.evidence.set_processing(evidence.id, ProcessingStatus.PROCESSED, None)
    return await refresh_review_state(runtime, repos, case)


async def _result(repos: Repositories, case: Case) -> ProcessingResult:
    evidence = await repos.evidence.list(case.id)
    fields = await repos.fields.list(case.id)
    questions = await repos.questions.list(case.id)
    return ProcessingResult(
        case_id=case.id,
        status=case.status.value,
        processed_evidence_count=sum(
            1 for item in evidence if item.processing_status is ProcessingStatus.PROCESSED
        ),
        field_count=sum(1 for item in fields if item.status is not FieldStatus.REJECTED),
        pending_question_count=sum(
            1 for item in questions if item.status is QuestionStatus.PENDING
        ),
    )


async def _record_failure(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    planned: Evidence,
    failure: EvidenceFailed,
) -> None:
    if failure.error.code not in PERMANENT_FAILURES:
        return
    async with runtime.transaction() as repos:
        try:
            case = await open_case(repos, case_id, token, runtime.now())
        except AppException as exc:
            if exc.code is ErrorCode.CASE_NOT_FOUND:
                return
            raise
        current = await repos.evidence.get(case.id, planned.id)
        if current is not None and _snapshot(current) == _snapshot(planned):
            await repos.evidence.set_processing(
                planned.id,
                ProcessingStatus.FAILED,
                failure.error.code.value,
            )


async def _plan_process(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    idempotency: IdempotencyContext,
) -> ProcessingPlan:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        require_state(case, PROCESS_STATES)
        evidence = await repos.evidence.list(case.id)
        if not evidence:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        claim = await claim_key(repos, idempotency, {})
        previous = replayed(claim, ProcessingResult)
        if previous is not None:
            return ProcessingPlan(targets=(), replay=previous)
        return ProcessingPlan(targets=tuple(_pending(evidence)))


async def _commit_process(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    idempotency: IdempotencyContext,
    plan: ProcessingPlan,
    drafts: Mapping[UUID, ExtractionDrafts],
) -> ProcessingResult:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, PROCESS_STATES)
        evidence = await repos.evidence.list(case.id)
        if not evidence:
            raise AppException(ErrorCode.INVALID_CASE_STATE)

        async def produce() -> ProcessingResult:
            pending = _pending(evidence)
            if not _same_evidence(plan.targets, pending):
                raise AppException(ErrorCode.INVALID_CASE_STATE)
            if not pending and case.status is CaseStatus.READY:
                return await _result(repos, case)
            updated = await _run_extraction(runtime, repos, case, pending, drafts)
            return await _result(repos, updated)

        return await run_idempotent(repos, idempotency, {}, ProcessingResult, 200, produce)


async def process_case(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    idempotency: IdempotencyContext,
) -> ProcessingResult:
    plan = await _plan_process(runtime, case_id, token, idempotency)
    if plan.replay is not None:
        return plan.replay
    try:
        drafts = await _extract_all(runtime, plan.targets)
    except EvidenceFailed as failure:
        planned = next(item for item in plan.targets if item.id == failure.evidence_id)
        await _record_failure(runtime, case_id, token, planned, failure)
        raise failure.error from failure
    return await _commit_process(runtime, case_id, token, idempotency, plan, drafts)


async def _plan_retry(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    evidence_id: UUID,
) -> Evidence:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        require_state(case, PROCESS_STATES)
        evidence = await repos.evidence.get(case.id, evidence_id)
        if evidence is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        if evidence.processing_status is not ProcessingStatus.FAILED:
            raise AppException(ErrorCode.INVALID_EVIDENCE_STATE)
        return evidence


async def _commit_retry(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    planned: Evidence,
    drafts: Mapping[UUID, ExtractionDrafts],
) -> EvidenceView:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, PROCESS_STATES)
        current = await repos.evidence.get(case.id, planned.id)
        if current is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        if _snapshot(current) != _snapshot(planned):
            raise AppException(ErrorCode.INVALID_EVIDENCE_STATE)
        await _run_extraction(runtime, repos, case, [current], drafts)
        refreshed = await repos.evidence.get(case.id, planned.id)
        if refreshed is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        return evidence_view(refreshed)


async def retry_evidence(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    evidence_id: UUID,
) -> EvidenceView:
    planned = await _plan_retry(runtime, case_id, token, evidence_id)
    try:
        drafts = await _extract_all(runtime, [planned])
    except EvidenceFailed as failure:
        await _record_failure(runtime, case_id, token, planned, failure)
        raise failure.error from failure
    return await _commit_retry(runtime, case_id, token, planned, drafts)
