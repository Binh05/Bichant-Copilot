from dataclasses import replace
from typing import Any
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import (
    invalid_value,
    open_case,
    require_state,
)
from app.features.casework.application.mapping import question_view
from app.features.casework.application.ports import Repositories
from app.features.casework.application.review_state import (
    refresh_review_state,
    reject_competing_values,
)
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import QuestionView
from app.features.casework.domain.case_policy import EDIT_STATES
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import validate_confirmed_value
from app.features.casework.domain.gaps import field_key_for_question
from app.features.casework.domain.records import ExtractedField, FollowUpQuestion
from app.features.casework.domain.states import FieldStatus, QuestionStatus

QUESTION_OPEN_STATES = EDIT_STATES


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
        field_key = field_key_for_question(question.question)
        if field_key is None:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        try:
            normalized = validate_confirmed_value(field_key, value)
        except InvalidValue as exc:
            raise invalid_value("answer.value", exc) from exc
        answer = {"value": normalized}
        if question.status is QuestionStatus.ANSWERED and question.answer == answer:
            return question_view(question)
        if question.status is not QuestionStatus.PENDING:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        saved = await repos.questions.save(
            replace(question, answer=answer, status=QuestionStatus.ANSWERED, answered_at=now)
        )
        existing = await repos.fields.list(case.id)
        adopted = ExtractedField(
            id=runtime.new_id(),
            case_id=case.id,
            evidence_id=None,
            field_key=field_key,
            raw_value=normalized,
            confidence=None,
            status=FieldStatus.CONFIRMED,
            confirmed_value=normalized,
            confirmed_at=now,
            created_at=now,
            updated_at=now,
            version=1,
        )
        await repos.fields.add_many([adopted])
        await reject_competing_values(repos, existing, adopted)
        await refresh_review_state(runtime, repos, case)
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
