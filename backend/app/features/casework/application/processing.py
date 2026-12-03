from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import open_case, require_state
from app.features.casework.application.batch_reading import (
    BatchReading,
    ReadingFailed,
    context_images,
    read_batch,
)
from app.features.casework.application.commands import IdempotencyContext
from app.features.casework.application.extraction_mapping import ExtractionDrafts
from app.features.casework.application.follow_up_planning import (
    choose_drafts,
    question_inputs,
    store_drafts,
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
from app.features.casework.domain.duplicates import same_transaction
from app.features.casework.domain.gaps import (
    QuestionDraft,
    QuestionInputs,
    value_signature,
)
from app.features.casework.domain.reader_notes import ReaderNote, merge_notes
from app.features.casework.domain.records import (
    Case,
    Evidence,
    ExtractedField,
    Transaction,
)
from app.features.casework.domain.states import (
    CaseStatus,
    FieldStatus,
    ProcessingStatus,
    QuestionStatus,
)

PERMANENT_FAILURES = frozenset(
    {ErrorCode.FIELD_VALUE_INVALID, ErrorCode.UNSUPPORTED_MEDIA_TYPE, ErrorCode.FILE_TOO_LARGE}
)
UNREADABLE_IMAGE = ErrorCode.UNSUPPORTED_MEDIA_TYPE

EvidenceSnapshot = tuple[UUID, bytes, str | None, ProcessingStatus]


@dataclass(frozen=True, slots=True)
class ProcessingPlan:
    targets: tuple[Evidence, ...]
    context: tuple[Evidence, ...] = ()
    replay: ProcessingResult | None = None


@dataclass(frozen=True, slots=True)
class ExtractionStep:
    replay: ProcessingResult | None = None
    inputs: QuestionInputs | None = None


def _snapshot(evidence: Evidence) -> EvidenceSnapshot:
    return evidence.id, evidence.sha256, evidence.storage_key, evidence.processing_status


def _same_evidence(planned: Sequence[Evidence], current: Sequence[Evidence]) -> bool:
    return frozenset(map(_snapshot, planned)) == frozenset(map(_snapshot, current))


def _pending(evidence: Sequence[Evidence]) -> list[Evidence]:
    return [item for item in evidence if item.processing_status is ProcessingStatus.PENDING]


def _field_identity(field_key: str, raw_value: object) -> tuple[str, str]:
    return field_key, value_signature(field_key, raw_value)


def _matched_transaction(candidate: Transaction, known: Sequence[Transaction]) -> Transaction | None:
    matches = [item for item in known if same_transaction(candidate, item)]
    if candidate.transaction_code:
        code = candidate.transaction_code.casefold()
        explicit = [
            item for item in matches
            if (item.transaction_code or item.suggested_transaction_code or "").casefold() == code
        ]
        if explicit:
            return explicit[0]
    if len(matches) == 1:
        return matches[0]
    return None


def _with_missing_code(current: Transaction, candidate: Transaction) -> Transaction:
    if current.transaction_code or current.suggested_transaction_code or not candidate.transaction_code:
        return current
    if current.is_confirmed:
        return replace(
            current,
            suggested_transaction_code=candidate.transaction_code,
            transaction_code_evidence_id=candidate.evidence_id,
        )
    return replace(
        current,
        transaction_code=candidate.transaction_code,
        transaction_code_evidence_id=candidate.evidence_id,
    )


async def _store_notes(
    repos: Repositories,
    case_id: UUID,
    notes: Mapping[UUID, tuple[ReaderNote, ...]],
) -> None:
    for evidence_id, found in notes.items():
        current = await repos.evidence.get(case_id, evidence_id)
        if current is None:
            continue
        merged = merge_notes(current.reader_notes, found)
        if merged != current.reader_notes:
            await repos.evidence.set_reader_notes(evidence_id, merged)


async def _run_extraction(
    runtime: Runtime,
    repos: Repositories,
    case: Case,
    targets: Sequence[Evidence],
    reading: BatchReading,
) -> Case:
    now = runtime.now()
    seen_fields = {
        _field_identity(item.field_key, item.raw_value) for item in await repos.fields.list(case.id)
    }
    known_transactions = list(await repos.transactions.list(case.id))
    for evidence in targets:
        if evidence.id in reading.unreadable:
            await repos.evidence.set_processing(evidence.id, ProcessingStatus.FAILED, UNREADABLE_IMAGE.value)
            continue
        if evidence.id in reading.incomplete:
            await repos.evidence.set_processing(evidence.id, ProcessingStatus.FAILED, ErrorCode.FIELD_VALUE_INVALID.value)
            continue
        drafts = reading.drafts.get(evidence.id, ExtractionDrafts())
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
            match = _matched_transaction(candidate, known_transactions)
            if match is not None:
                enriched = _with_missing_code(match, candidate)
                if enriched is not match:
                    known_transactions[known_transactions.index(match)] = await repos.transactions.save(enriched)
                continue
            known_transactions.append(candidate)
            new_transactions.append(candidate)
        await repos.fields.add_many(new_fields)
        await repos.transactions.add_many(new_transactions)
        await repos.evidence.set_processing(evidence.id, ProcessingStatus.PROCESSED, None)
    await _store_notes(repos, case.id, reading.notes)
    return await refresh_review_state(runtime, repos, case)


def _count(evidence: Sequence[Evidence], status: ProcessingStatus) -> int:
    return sum(1 for item in evidence if item.processing_status is status)


async def _result(repos: Repositories, case: Case) -> ProcessingResult:
    evidence = await repos.evidence.list(case.id)
    fields = await repos.fields.list(case.id)
    questions = await repos.questions.list(case.id)
    return ProcessingResult(
        case_id=case.id,
        status=case.status.value,
        processed_evidence_count=_count(evidence, ProcessingStatus.PROCESSED),
        field_count=sum(1 for item in fields if item.status is not FieldStatus.REJECTED),
        pending_question_count=sum(
            1 for item in questions if item.status is QuestionStatus.PENDING
        ),
        failed_evidence_count=_count(evidence, ProcessingStatus.FAILED),
    )


async def _record_failure(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    planned: Sequence[Evidence],
    failure: ReadingFailed,
) -> None:
    if failure.error.code not in PERMANENT_FAILURES:
        return
    failed = set(failure.evidence_ids)
    async with runtime.transaction() as repos:
        try:
            case = await open_case(repos, case_id, token, runtime.now())
        except AppException as exc:
            if exc.code is ErrorCode.CASE_NOT_FOUND:
                return
            raise
        for item in planned:
            if item.id not in failed:
                continue
            current = await repos.evidence.get(case.id, item.id)
            if current is not None and _snapshot(current) == _snapshot(item):
                await repos.evidence.set_processing(
                    item.id,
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
        return ProcessingPlan(targets=tuple(_pending(evidence)), context=context_images(evidence))


async def _commit_extraction(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    idempotency: IdempotencyContext,
    plan: ProcessingPlan,
    reading: BatchReading,
) -> ExtractionStep:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, PROCESS_STATES)
        evidence = await repos.evidence.list(case.id)
        if not evidence:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        previous = replayed(await claim_key(repos, idempotency, {}), ProcessingResult)
        if previous is not None:
            return ExtractionStep(replay=previous)
        pending = _pending(evidence)
        if not _same_evidence(plan.targets, pending):
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        if not pending and case.status is CaseStatus.READY:
            return ExtractionStep()
        updated = await _run_extraction(runtime, repos, case, pending, reading)
        return ExtractionStep(inputs=await question_inputs(repos, updated))


async def _commit_questions(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    idempotency: IdempotencyContext,
    drafts: tuple[QuestionDraft, ...],
) -> ProcessingResult:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, PROCESS_STATES)

        async def produce() -> ProcessingResult:
            return await _result(repos, await store_drafts(runtime, repos, case, drafts))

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
        reading = await read_batch(runtime, case_id, plan.targets, plan.context)
    except ReadingFailed as failure:
        await _record_failure(runtime, case_id, token, plan.targets, failure)
        raise failure.error from failure
    step = await _commit_extraction(runtime, case_id, token, idempotency, plan, reading)
    if step.replay is not None:
        return step.replay
    drafts = await choose_drafts(runtime, step.inputs)
    return await _commit_questions(runtime, case_id, token, idempotency, drafts)


async def _plan_retry(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    evidence_id: UUID,
) -> ProcessingPlan:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        require_state(case, PROCESS_STATES)
        evidence = await repos.evidence.get(case.id, evidence_id)
        if evidence is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        if evidence.processing_status is not ProcessingStatus.FAILED:
            raise AppException(ErrorCode.INVALID_EVIDENCE_STATE)
        context = context_images(await repos.evidence.list(case.id), exclude={evidence.id})
        return ProcessingPlan(targets=(evidence,), context=context)


async def _commit_retry(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    planned: Evidence,
    reading: BatchReading,
) -> QuestionInputs | None:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, PROCESS_STATES)
        current = await repos.evidence.get(case.id, planned.id)
        if current is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        if _snapshot(current) != _snapshot(planned):
            raise AppException(ErrorCode.INVALID_EVIDENCE_STATE)
        updated = await _run_extraction(runtime, repos, case, [current], reading)
        return await question_inputs(repos, updated)


async def _finish_retry(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    evidence_id: UUID,
    drafts: tuple[QuestionDraft, ...],
) -> EvidenceView:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, PROCESS_STATES)
        await store_drafts(runtime, repos, case, drafts)
        refreshed = await repos.evidence.get(case.id, evidence_id)
        if refreshed is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        return evidence_view(refreshed)


async def retry_evidence(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    evidence_id: UUID,
) -> EvidenceView:
    plan = await _plan_retry(runtime, case_id, token, evidence_id)
    try:
        reading = await read_batch(runtime, case_id, plan.targets, plan.context)
    except ReadingFailed as failure:
        await _record_failure(runtime, case_id, token, plan.targets, failure)
        raise failure.error from failure
    inputs = await _commit_retry(runtime, case_id, token, plan.targets[0], reading)
    drafts = await choose_drafts(runtime, inputs)
    return await _finish_retry(runtime, case_id, token, plan.targets[0].id, drafts)
