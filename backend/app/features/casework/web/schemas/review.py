from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import model_validator

from app.features.casework.application.commands import FieldDecision
from app.features.casework.web.schemas.common import RequestSchema, ResponseSchema


class FieldDecisionRequest(RequestSchema):
    action: Literal["confirm", "reject"]
    confirmed_value: Any = None

    @model_validator(mode="after")
    def reject_has_no_value(self) -> Self:
        if self.action == "reject" and "confirmed_value" in self.model_fields_set:
            raise ValueError("confirmed_value is not allowed when rejecting")
        return self

    def to_decision(self) -> FieldDecision:
        return FieldDecision(
            action=self.action,
            has_value="confirmed_value" in self.model_fields_set,
            value=self.confirmed_value,
        )


class FieldSchema(ResponseSchema):
    id: UUID
    evidence_id: UUID | None
    field_key: str
    raw_value: Any
    confidence: float | None
    status: str
    confirmed_value: Any | None
    confirmed_at: datetime | None
    version: int


class TransactionSchema(ResponseSchema):
    id: UUID
    evidence_id: UUID | None
    direction: str
    amount_vnd: int
    occurred_at: datetime
    transaction_code: str | None
    transaction_code_evidence_id: UUID | None = None
    suggested_transaction_code: str | None = None
    bank_name: str | None
    counterparty_name: str | None
    counterparty_account_masked: str | None
    is_confirmed: bool
    version: int


class ConflictSchema(ResponseSchema):
    field_key: str
    field_ids: list[UUID]


class SourceImageSchema(ResponseSchema):
    evidence_id: UUID
    url: str
    expires_at: datetime
    expires_in_seconds: int


class ReaderNoteSchema(ResponseSchema):
    evidence_id: UUID
    kind: str
    message: str


class ReviewSchema(ResponseSchema):
    fields: list[FieldSchema]
    transactions: list[TransactionSchema]
    conflicts: list[ConflictSchema]
    required_field_keys: list[str]
    source_images: list[SourceImageSchema]
    notes: list[ReaderNoteSchema]


class QuestionSchema(ResponseSchema):
    id: UUID
    sequence_no: int
    question: str
    reason: str
    status: str
    answer: dict[str, Any] | None
    answered_at: datetime | None
    target_field: str | None
    transaction_ids: list[UUID]
    allow_upload: bool
    written_by: str


class QuestionListSchema(ResponseSchema):
    items: list[QuestionSchema]


class AnswerPayload(RequestSchema):
    value: Any


class AnswerRequest(RequestSchema):
    answer: AnswerPayload


class ReporterRequest(RequestSchema):
    full_name: str
    phone: str
    address: str | None = None
    date_of_birth: str | None = None
    id_number: str | None = None
    id_issued_on: str | None = None
    id_issued_by: str | None = None

    def to_details(self) -> dict[str, str | None]:
        return self.model_dump()


class ReporterSchema(ResponseSchema):
    full_name: str
    phone: str
    address: str | None
    date_of_birth: str | None
    id_number: str | None
    id_issued_on: str | None
    id_issued_by: str | None
