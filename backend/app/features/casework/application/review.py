from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import (
    invalid_value,
    open_case,
    require_current_version,
    require_state,
)
from app.features.casework.application.commands import FieldDecision
from app.features.casework.application.mapping import field_view, transaction_views
from app.features.casework.application.review_state import (
    move_case,
    refresh_review_state,
    reject_competing_values,
)
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import (
    ConflictView,
    FieldView,
    ReaderNoteView,
    ReviewView,
    SourceImageView,
)
from app.features.casework.domain.case_policy import (
    EDIT_STATES,
    REVIEW_STATES,
    status_after_edit,
)
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import validate_confirmed_value
from app.features.casework.domain.gaps import REQUIRED_FIELD_KEYS
from app.features.casework.domain.reader_notes import note_message
from app.features.casework.domain.records import Evidence, ExtractedField, Transaction
from app.features.casework.domain.states import (
    SIGNED_URL_TTL_SECONDS,
    EvidenceType,
    FieldStatus,
)


def _source_images(
    runtime: Runtime,
    evidence: Sequence[Evidence],
    fields: Sequence[ExtractedField],
    transactions: Sequence[Transaction],
) -> tuple[SourceImageView, ...]:
    referenced = {item.evidence_id for item in fields} | {item.evidence_id for item in transactions}
    referenced |= {item.transaction_code_evidence_id for item in transactions}
    referenced |= {item.id for item in evidence if item.reader_notes}
    images: list[SourceImageView] = []
    for item in evidence:
        if item.evidence_type is not EvidenceType.IMAGE or item.storage_key is None or item.id not in referenced:
            continue
        access = runtime.storage.signed_access(item.storage_key, SIGNED_URL_TTL_SECONDS)
        images.append(
            SourceImageView(
                evidence_id=item.id,
                url=access.url,
                expires_at=access.expires_at,
                expires_in_seconds=access.expires_in_seconds,
            )
        )
    return tuple(images)


async def read_review(runtime: Runtime, case_id: UUID, token: str) -> ReviewView:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        fields = await repos.fields.list(case.id)
        transactions = await repos.transactions.list(case.id)
        grouped: dict[str, list[UUID]] = defaultdict(list)
        for field in fields:
            if field.status is FieldStatus.CONFLICT:
                grouped[field.field_key].append(field.id)
        evidence = await repos.evidence.list(case.id)
        return ReviewView(
            fields=tuple(field_view(field) for field in fields),
            transactions=await transaction_views(repos, transactions),
            conflicts=tuple(
                ConflictView(field_key=key, field_ids=tuple(ids)) for key, ids in sorted(grouped.items())
            ),
            required_field_keys=REQUIRED_FIELD_KEYS,
            source_images=_source_images(runtime, evidence, fields, transactions),
            notes=tuple(
                ReaderNoteView(evidence_id=item.id, kind=note.kind, message=note_message(note))
                for item in evidence
                for note in item.reader_notes
            ),
        )


async def decide_field(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    field_id: UUID,
    if_match: str | None,
    decision: FieldDecision,
) -> FieldView:
    async with runtime.transaction() as repos:
        now = runtime.now()
        case = await open_case(repos, case_id, token, now)
        require_state(case, EDIT_STATES)
        field = await repos.fields.get(case.id, field_id)
        if field is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        require_current_version(if_match, field.version)
        if decision.action == "reject":
            saved = await repos.fields.save(
                replace(field, status=FieldStatus.REJECTED, confirmed_value=None, confirmed_at=None)
            )
        else:
            candidate = decision.value if decision.has_value else field.raw_value
            try:
                value = validate_confirmed_value(field.field_key, candidate)
            except InvalidValue as exc:
                raise invalid_value("confirmed_value", exc) from exc
            saved = await repos.fields.save(
                replace(field, status=FieldStatus.CONFIRMED, confirmed_value=value, confirmed_at=now)
            )
            await reject_competing_values(repos, await repos.fields.list(case.id), saved)
        if case.status in REVIEW_STATES:
            await refresh_review_state(runtime, repos, case)
        else:
            await move_case(repos, case, status_after_edit(case.status), runtime)
        refreshed = await repos.fields.get(case.id, saved.id)
        return field_view(refreshed or saved)
