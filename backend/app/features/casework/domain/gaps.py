import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Final
from uuid import UUID

from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import validate_confirmed_value
from app.features.casework.domain.records import (
    Case,
    Evidence,
    ExtractedField,
    FollowUpQuestion,
    Transaction,
)
from app.features.casework.domain.states import (
    MAX_FOLLOW_UP_QUESTIONS,
    FieldStatus,
    QuestionAuthor,
    QuestionStatus,
    QuestionTarget,
)

REPORTER_NAME_KEY: Final = "victim.full_name"
REPORTER_PHONE_KEY: Final = "victim.phone"
REQUIRED_FIELD_KEYS = (REPORTER_NAME_KEY, REPORTER_PHONE_KEY)
REPORTER_FIELD_KEYS: Final = {
    "full_name": REPORTER_NAME_KEY,
    "phone": REPORTER_PHONE_KEY,
    "address": "victim.address",
    "date_of_birth": "victim.date_of_birth",
    "id_number": "victim.id_number",
    "id_issued_on": "victim.id_issued_on",
    "id_issued_by": "victim.id_issued_by",
}
SINGLE_VALUE_KEYS = frozenset(
    {
        *REPORTER_FIELD_KEYS.values(),
        "incident.summary",
        "incident.started_at",
    }
)
VIETNAM_TIME: Final = timezone(timedelta(hours=7))


@dataclass(frozen=True, slots=True)
class RequiredReporterField:
    key: str
    detail_field: str
    message: str


REQUIRED_REPORTER_FIELDS: Final = (
    RequiredReporterField(REPORTER_NAME_KEY, "reporter.full_name", "Cần nhập họ tên người trình báo."),
    RequiredReporterField(REPORTER_PHONE_KEY, "reporter.phone", "Cần nhập số điện thoại người trình báo."),
)


@dataclass(frozen=True, slots=True)
class QuestionTemplate:
    question: str
    reason: str


QUESTION_TEMPLATES: Final = {
    QuestionTarget.TRANSACTION_CODE: QuestionTemplate(
        question="Mã giao dịch của {money} là gì? Bạn điền vào hoặc gửi ảnh rõ hơn nhé.",
        reason="Ngân hàng cần mã giao dịch để tra soát.",
    ),
    QuestionTarget.COUNTERPARTY_ACCOUNT: QuestionTemplate(
        question="Số tài khoản và ngân hàng của người nhận {money} là gì? Bạn điền vào hoặc gửi ảnh rõ hơn nhé.",
        reason="Cần để lập đề nghị tra soát giao dịch.",
    ),
    QuestionTarget.BANK_NAME: QuestionTemplate(
        question="Bạn chuyển {money} từ ngân hàng hoặc ví nào? Bạn điền vào hoặc gửi ảnh rõ hơn nhé.",
        reason="Cần để biết phải gọi tổng đài ngân hàng nào.",
    ),
    QuestionTarget.AMOUNT_VND: QuestionTemplate(
        question="Số tiền chính xác của {money} là bao nhiêu? Bạn điền vào hoặc gửi ảnh rõ hơn nhé.",
        reason="Số tiền cần đúng để tính thiệt hại.",
    ),
    QuestionTarget.OCCURRED_AT: QuestionTemplate(
        question="Khoản {amount} được chuyển lúc mấy giờ, ngày nào? Bạn điền vào hoặc gửi ảnh rõ hơn nhé.",
        reason="Giờ chuyển tiền quyết định việc nào cần làm gấp.",
    ),
    QuestionTarget.DIRECTION: QuestionTemplate(
        question="Bạn chuyển đi hay nhận về {money}?",
        reason="Cần để tính đúng số tiền bị mất.",
    ),
    QuestionTarget.ROLE: QuestionTemplate(
        question="Có phải {money} thuộc vụ lừa đảo này không?",
        reason="Chỉ khoản thuộc vụ mới được tính vào thiệt hại.",
    ),
}


@dataclass(frozen=True, slots=True)
class QuestionDraft:
    target_field: QuestionTarget
    transaction_ids: tuple[UUID, ...]
    gap_code: str
    question: str
    reason: str
    allow_upload: bool
    written_by: QuestionAuthor


@dataclass(frozen=True, slots=True)
class QuestionInputs:
    case: Case
    transactions: tuple[Transaction, ...]
    evidence: tuple[Evidence, ...]
    fields: tuple[ExtractedField, ...]
    questions: tuple[FollowUpQuestion, ...]


@dataclass(frozen=True, slots=True)
class Blocker:
    field: str
    code: str
    message: str


def format_vnd(amount: int) -> str:
    return f"{amount:,}".replace(",", ".") + "đ"


def _money(amount_vnd: int, occurred_at: datetime) -> str:
    return f"khoản {format_vnd(amount_vnd)} lúc {occurred_at.astimezone(VIETNAM_TIME):%H:%M}"


def template_question(target: QuestionTarget, amount_vnd: int, occurred_at: datetime) -> QuestionTemplate:
    template = QUESTION_TEMPLATES[target]
    return QuestionTemplate(
        question=template.question.format(money=_money(amount_vnd, occurred_at), amount=format_vnd(amount_vnd)),
        reason=template.reason,
    )


def allows_upload(target: QuestionTarget) -> bool:
    return target is not QuestionTarget.ROLE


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


def _target_key(target: QuestionTarget | None, transaction_ids: Sequence[UUID]) -> tuple[str, tuple[str, ...]] | None:
    return None if target is None else (target.value, tuple(sorted(str(item) for item in transaction_ids)))


def accepted_drafts(
    drafts: Sequence[QuestionDraft],
    questions: Sequence[FollowUpQuestion],
    known_transactions: frozenset[UUID],
) -> list[QuestionDraft]:
    asked_codes = {question.gap_code for question in questions if question.gap_code}
    asked_targets = {
        key for question in questions if (key := _target_key(question.target_field, question.target_transaction_ids))
    }
    capacity = MAX_FOLLOW_UP_QUESTIONS - len(questions)
    accepted: list[QuestionDraft] = []
    for draft in drafts:
        key = _target_key(draft.target_field, draft.transaction_ids)
        if (
            len(accepted) >= capacity
            or not draft.transaction_ids
            or not set(draft.transaction_ids) <= known_transactions
            or draft.gap_code in asked_codes
            or key in asked_targets
        ):
            continue
        asked_codes.add(draft.gap_code)
        asked_targets.add(key)
        accepted.append(draft)
    return accepted


def next_sequence_numbers(questions: Sequence[FollowUpQuestion], count: int) -> list[int]:
    start = max((question.sequence_no for question in questions), default=0) + 1
    return [number for number in range(start, start + count) if number <= MAX_FOLLOW_UP_QUESTIONS]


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
    for required in REQUIRED_REPORTER_FIELDS:
        if required.key not in confirmed_keys:
            blockers.append(Blocker(required.detail_field, "FIELD_REQUIRED", required.message))
    return blockers
