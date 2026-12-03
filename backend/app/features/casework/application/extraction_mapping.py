from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.features.casework.domain.states import Direction
from app.features.casework.domain.text_extraction import (
    TEXT_CANDIDATE_CONFIDENCE,
    extract_text_candidates,
)
from app.platform.llm.schemas import VisionAccount, VisionExtraction


@dataclass(frozen=True, slots=True)
class FieldDraft:
    field_key: str
    raw_value: Any
    confidence: float | None


@dataclass(frozen=True, slots=True)
class TransactionDraft:
    direction: Direction
    amount_vnd: int
    occurred_at: datetime
    transaction_code: str | None
    bank_name: str | None
    counterparty_name: str | None


@dataclass(frozen=True, slots=True)
class ExtractionDrafts:
    fields: list[FieldDraft] = field(default_factory=list)
    transactions: list[TransactionDraft] = field(default_factory=list)


def _account(value: VisionAccount) -> dict[str, Any]:
    return {"account_number": value.account_number, "bank_code": value.bank_code}


def _raw(value: Any) -> Any:
    return _account(value) if isinstance(value, VisionAccount) else value


def _confidence(value: float) -> float:
    return round(min(max(value, 0.0), 1.0), 3)


def from_vision(extraction: VisionExtraction) -> ExtractionDrafts:
    drafts = ExtractionDrafts()
    for item in extraction.fields:
        drafts.fields.append(FieldDraft(item.field_key, _raw(item.value), _confidence(item.confidence)))
    for item in extraction.transactions:
        confidence = _confidence(item.confidence)
        if item.counterparty_account is not None and item.direction == Direction.OUTGOING.value:
            drafts.fields.append(
                FieldDraft("recipient.account_number", _account(item.counterparty_account), confidence)
            )
        if item.occurred_at is None:
            drafts.fields.append(FieldDraft("transaction.amount_vnd", item.amount_vnd, confidence))
            drafts.fields.append(FieldDraft("transaction.direction", item.direction, confidence))
            if item.transaction_code:
                drafts.fields.append(FieldDraft("transaction.code", item.transaction_code, confidence))
            continue
        drafts.transactions.append(
            TransactionDraft(
                direction=Direction(item.direction),
                amount_vnd=item.amount_vnd,
                occurred_at=item.occurred_at.astimezone(UTC),
                transaction_code=item.transaction_code,
                bank_name=item.bank_name,
                counterparty_name=item.counterparty_name,
            )
        )
    return drafts


def from_text(content: str) -> ExtractionDrafts:
    return ExtractionDrafts(
        fields=[
            FieldDraft(candidate.field_key, candidate.value, TEXT_CANDIDATE_CONFIDENCE)
            for candidate in extract_text_candidates(content)
        ]
    )
