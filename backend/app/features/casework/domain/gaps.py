import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import validate_confirmed_value
from app.features.casework.domain.records import ExtractedField, FollowUpQuestion
from app.features.casework.domain.states import (
    MAX_FOLLOW_UP_QUESTIONS,
    FieldStatus,
    QuestionStatus,
)

REQUIRED_FIELD_KEYS = ("recipient.account_number", "victim.full_name", "victim.phone")
SINGLE_VALUE_KEYS = frozenset(
    {
        "victim.full_name",
        "victim.phone",
        "victim.address",
        "incident.summary",
        "incident.started_at",
    }
)


@dataclass(frozen=True, slots=True)
class QuestionTemplate:
    question: str
    reason: str
    required_message: str


QUESTION_CATALOG: dict[str, QuestionTemplate] = {
    "recipient.account_number": QuestionTemplate(
        question="Số tài khoản và ngân hàng của người nhận tiền là gì?",
        reason="Cần để lập đề nghị tra soát giao dịch.",
        required_message="Cần xác nhận số tài khoản nhận.",
    ),
    "victim.full_name": QuestionTemplate(
        question="Họ và tên đầy đủ của người trình báo là gì?",
        reason="Cần để điền vào đề nghị tra soát và bản tường trình.",
        required_message="Cần xác nhận họ tên người trình báo.",
    ),
    "victim.phone": QuestionTemplate(
        question="Số điện thoại liên hệ của người trình báo là gì?",
        reason="Cần để ngân hàng hoặc cơ quan tiếp nhận liên hệ lại.",
        required_message="Cần xác nhận số điện thoại người trình báo.",
    ),
}

_KEY_BY_QUESTION = {template.question: key for key, template in QUESTION_CATALOG.items()}


@dataclass(frozen=True, slots=True)
class QuestionDraft:
    sequence_no: int
    question: str
    reason: str


@dataclass(frozen=True, slots=True)
class Blocker:
    field: str
    code: str
    message: str


def field_key_for_question(question: str) -> str | None:
    return _KEY_BY_QUESTION.get(question)


def value_signature(field_key: str, value: Any) -> str:
    try:
        normalized = validate_confirmed_value(field_key, value)
    except InvalidValue:
        normalized = value.casefold().strip() if isinstance(value, str) else value
    return json.dumps(normalized, sort_keys=True, ensure_ascii=False, default=str)


def field_signature(field: ExtractedField) -> str:
    value = field.confirmed_value if field.status is FieldStatus.CONFIRMED else field.raw_value
    return value_signature(field.field_key, value)


def resolve_conflicts(fields: Sequence[ExtractedField]) -> dict[UUID, FieldStatus]:
    changes: dict[UUID, FieldStatus] = {}
    for key in SINGLE_VALUE_KEYS:
        group = [
            field
            for field in fields
            if field.field_key == key and field.status is not FieldStatus.REJECTED
        ]
        conflicted = len({field_signature(field) for field in group}) > 1
        target = FieldStatus.CONFLICT if conflicted else FieldStatus.EXTRACTED
        for field in group:
            if field.status is not FieldStatus.CONFIRMED and field.status is not target:
                changes[field.id] = target
    return changes


def plan_questions(
    fields: Sequence[ExtractedField],
    questions: Sequence[FollowUpQuestion],
) -> list[QuestionDraft]:
    asked = {question.question for question in questions}
    active_keys = {field.field_key for field in fields if field.status is not FieldStatus.REJECTED}
    capacity = MAX_FOLLOW_UP_QUESTIONS - len(questions)
    next_number = max((question.sequence_no for question in questions), default=0) + 1
    drafts: list[QuestionDraft] = []
    for key in REQUIRED_FIELD_KEYS:
        template = QUESTION_CATALOG[key]
        if key in active_keys or template.question in asked or len(drafts) >= capacity:
            continue
        drafts.append(
            QuestionDraft(
                sequence_no=next_number + len(drafts),
                question=template.question,
                reason=template.reason,
            )
        )
    return drafts


def confirmation_blockers(
    fields: Sequence[ExtractedField],
    questions: Sequence[FollowUpQuestion],
) -> list[Blocker]:
    blockers: list[Blocker] = []
    if any(question.status is QuestionStatus.PENDING for question in questions):
        blockers.append(
            Blocker("follow_up_questions", "QUESTION_PENDING", "Còn câu hỏi chưa trả lời hoặc bỏ qua.")
        )
    for key in sorted({field.field_key for field in fields if field.status is FieldStatus.CONFLICT}):
        blockers.append(Blocker(key, "FIELD_CONFLICT", "Có nhiều giá trị khác nhau, cần chọn một giá trị."))
    confirmed_keys = {field.field_key for field in fields if field.status is FieldStatus.CONFIRMED}
    asked = {question.question for question in questions}
    for key in REQUIRED_FIELD_KEYS:
        template = QUESTION_CATALOG[key]
        if key not in confirmed_keys and template.question not in asked:
            blockers.append(Blocker(key, "FIELD_REQUIRED", template.required_message))
    return blockers
