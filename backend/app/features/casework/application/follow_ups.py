from dataclasses import replace
from typing import Any, Final
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.casework.application.access import (
    invalid_value,
    open_case,
    require_state,
)
from app.features.casework.application.derived_data import account_entity_id
from app.features.casework.application.mapping import question_view
from app.features.casework.application.ports import Repositories
from app.features.casework.application.review_state import (
    move_case,
    refresh_review_state,
)
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import QuestionView
from app.features.casework.domain.answers import ACCOUNT_FIELD_KEY, normalize_answer
from app.features.casework.domain.case_policy import (
    EDIT_STATES,
    REVIEW_STATES,
    status_after_edit,
)
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import normalize_instant
from app.features.casework.domain.gaps import field_signature, value_signature
from app.features.casework.domain.records import (
    Case,
    ExtractedField,
    FollowUpQuestion,
    Transaction,
)
from app.features.casework.domain.states import (
    Direction,
    FieldStatus,
    QuestionStatus,
    QuestionTarget,
)

QUESTION_OPEN_STATES = EDIT_STATES
MISSING_TRANSACTION: Final = ErrorDetail(
    field="answer",
    code="TRANSACTION_NOT_FOUND",
    message="Giao dịch của câu hỏi này đã bị xóa. Bạn bỏ qua câu hỏi này nhé.",
)


async def list_questions(runtime: Runtime, case_id: UUID, token: str) -> tuple[QuestionView, ...]:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        questions = await repos.questions.list(case.id)
        return tuple(question_view(question) for question in sorted(questions, key=lambda item: item.sequence_no))


async def _load_question(repos: Repositories, case_id: UUID, question_id: UUID) -> FollowUpQuestion:
    question = await repos.questions.get(case_id, question_id)
    if question is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    return question


async def _targets(repos: Repositories, case_id: UUID, question: FollowUpQuestion) -> list[Transaction]:
    found = [await repos.transactions.get(case_id, item) for item in question.target_transaction_ids]
    transactions = [item for item in found if item is not None]
    if not transactions or len(transactions) != len(found):
        raise AppException(ErrorCode.INVALID_CASE_STATE, details=[MISSING_TRANSACTION])
    return transactions


def _written(transaction: Transaction, target: QuestionTarget, value: Any) -> Transaction:
    match target:
        case QuestionTarget.AMOUNT_VND:
            return replace(transaction, amount_vnd=value)
        case QuestionTarget.OCCURRED_AT:
            return replace(transaction, occurred_at=normalize_instant(value))
        case QuestionTarget.TRANSACTION_CODE:
            return replace(
                transaction,
                transaction_code=value,
                transaction_code_evidence_id=None,
                suggested_transaction_code=None,
            )
        case QuestionTarget.BANK_NAME:
            return replace(transaction, bank_name=value)
        case QuestionTarget.DIRECTION:
            return replace(transaction, direction=Direction(value))
        case _:
            return transaction


async def _adopt_account(runtime: Runtime, repos: Repositories, case: Case, account: dict[str, str]) -> None:
    signature = value_signature(ACCOUNT_FIELD_KEY, account)
    same = [
        field
        for field in await repos.fields.list(case.id)
        if field.field_key == ACCOUNT_FIELD_KEY
        and field.status is not FieldStatus.REJECTED
        and field_signature(field) == signature
    ]
    now = runtime.now()
    if any(field.status is FieldStatus.CONFIRMED for field in same):
        return
    if same:
        await repos.fields.save(replace(same[0], status=FieldStatus.CONFIRMED, confirmed_value=account, confirmed_at=now))
        return
    await repos.fields.add_many(
        [
            ExtractedField(
                id=runtime.new_id(),
                case_id=case.id,
                evidence_id=None,
                field_key=ACCOUNT_FIELD_KEY,
                raw_value=account,
                confidence=None,
                status=FieldStatus.CONFIRMED,
                confirmed_value=account,
                confirmed_at=now,
                created_at=now,
                updated_at=now,
                version=1,
            )
        ]
    )


async def _write_answer(
    runtime: Runtime,
    repos: Repositories,
    case: Case,
    question: FollowUpQuestion,
    target: QuestionTarget,
    value: Any,
) -> None:
    transactions = await _targets(repos, case.id, question)
    if target is QuestionTarget.ROLE:
        return
    if target is QuestionTarget.COUNTERPARTY_ACCOUNT:
        entity_id = await account_entity_id(runtime, repos, value)
        for transaction in transactions:
            await repos.transactions.save(replace(transaction, counterparty_entity_id=entity_id))
        await _adopt_account(runtime, repos, case, value)
        return
    for transaction in transactions:
        await repos.transactions.save(_written(transaction, target, value))


async def answer_question(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    question_id: UUID,
    value: Any,
) -> QuestionView:
    async with runtime.transaction() as repos:
        now = runtime.now()
        case = await open_case(repos, case_id, token, now)
        require_state(case, QUESTION_OPEN_STATES)
        question = await _load_question(repos, case.id, question_id)
        target = question.target_field
        if target is None:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        try:
            normalized = normalize_answer(target, value)
        except InvalidValue as exc:
            raise invalid_value("answer.value", exc) from exc
        answer = {"value": normalized}
        if question.status is QuestionStatus.ANSWERED and question.answer == answer:
            return question_view(question)
        if question.status is not QuestionStatus.PENDING:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        await _write_answer(runtime, repos, case, question, target, normalized)
        saved = await repos.questions.save(
            replace(question, answer=answer, status=QuestionStatus.ANSWERED, answered_at=now)
        )
        if case.status in REVIEW_STATES:
            await refresh_review_state(runtime, repos, case)
        else:
            await move_case(repos, case, status_after_edit(case.status), runtime)
        return question_view(saved)


async def skip_question(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    question_id: UUID,
) -> QuestionView:
    async with runtime.transaction() as repos:
        now = runtime.now()
        case = await open_case(repos, case_id, token, now)
        require_state(case, QUESTION_OPEN_STATES)
        question = await _load_question(repos, case.id, question_id)
        if question.status is QuestionStatus.SKIPPED:
            return question_view(question)
        if question.status is not QuestionStatus.PENDING:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        saved = await repos.questions.save(
            replace(question, status=QuestionStatus.SKIPPED, answered_at=now)
        )
        await refresh_review_state(runtime, repos, case)
        return question_view(saved)
