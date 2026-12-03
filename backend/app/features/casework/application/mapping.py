from collections.abc import Mapping, Sequence
from uuid import UUID

from app.features.casework.application.ports import Repositories
from app.features.casework.application.views import (
    ActionItemView,
    EvidenceView,
    FieldView,
    QuestionView,
    SourceRefView,
    TotalsView,
    TransactionView,
)
from app.features.casework.domain.action_plan import SourceRefValue
from app.features.casework.domain.records import (
    ActionItem,
    Entity,
    Evidence,
    ExtractedField,
    FollowUpQuestion,
    Transaction,
)
from app.features.casework.domain.timeline import Totals


def totals_view(totals: Totals) -> TotalsView:
    return TotalsView(
        total_outgoing_vnd=totals.total_outgoing_vnd,
        total_incoming_vnd=totals.total_incoming_vnd,
        loss_vnd=totals.loss_vnd,
    )


def evidence_view(evidence: Evidence, *, include_text: bool = False) -> EvidenceView:
    return EvidenceView(
        id=evidence.id,
        evidence_type=evidence.evidence_type.value,
        original_filename=evidence.original_filename,
        mime_type=evidence.mime_type,
        size_bytes=evidence.size_bytes,
        processing_status=evidence.processing_status.value,
        error_code=evidence.error_code,
        created_at=evidence.created_at,
        content_text=evidence.content_text if include_text else None,
    )


def field_view(field: ExtractedField) -> FieldView:
    return FieldView(
        id=field.id,
        evidence_id=field.evidence_id,
        field_key=field.field_key,
        raw_value=field.raw_value,
        confidence=field.confidence,
        status=field.status.value,
        confirmed_value=field.confirmed_value,
        confirmed_at=field.confirmed_at,
        version=field.version,
    )


def transaction_view(transaction: Transaction, entities: Mapping[UUID, Entity]) -> TransactionView:
    entity = entities.get(transaction.counterparty_entity_id) if transaction.counterparty_entity_id else None
    return TransactionView(
        id=transaction.id,
        evidence_id=transaction.evidence_id,
        direction=transaction.direction.value,
        amount_vnd=transaction.amount_vnd,
        occurred_at=transaction.occurred_at,
        transaction_code=transaction.transaction_code,
        transaction_code_evidence_id=transaction.transaction_code_evidence_id,
        suggested_transaction_code=transaction.suggested_transaction_code,
        bank_name=transaction.bank_name,
        counterparty_name=transaction.counterparty_name,
        counterparty_account_masked=entity.masked_value if entity else None,
        is_confirmed=transaction.is_confirmed,
        version=transaction.version,
    )


async def transaction_views(
    repos: Repositories,
    transactions: Sequence[Transaction],
) -> tuple[TransactionView, ...]:
    entity_ids = [item.counterparty_entity_id for item in transactions if item.counterparty_entity_id]
    entities = await repos.entities.by_ids(entity_ids) if entity_ids else {}
    return tuple(transaction_view(item, entities) for item in transactions)


def question_view(question: FollowUpQuestion) -> QuestionView:
    return QuestionView(
        id=question.id,
        sequence_no=question.sequence_no,
        question=question.question,
        reason=question.reason,
        status=question.status.value,
        answer=question.answer,
        answered_at=question.answered_at,
        target_field=question.target_field.value if question.target_field else None,
        transaction_ids=question.target_transaction_ids,
        allow_upload=question.allow_upload,
        written_by=question.written_by.value,
    )


def source_ref_view(source: SourceRefValue) -> SourceRefView:
    return SourceRefView(
        org=source.org,
        label=source.label,
        title=source.title,
        url=source.url,
        published=source.published,
    )


def action_item_view(item: ActionItem) -> ActionItemView:
    return ActionItemView(
        id=item.id,
        rule_code=item.rule_code,
        title=item.title,
        instructions=item.instructions,
        priority=item.priority,
        due_at=item.due_at,
        status=item.status.value,
        completed_at=item.completed_at,
        version=item.version,
        sources=tuple(source_ref_view(source) for source in item.sources),
    )
