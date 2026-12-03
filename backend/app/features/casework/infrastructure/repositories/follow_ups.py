from __future__ import annotations

from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.records import FollowUpQuestion
from app.features.casework.domain.states import (
    QuestionAuthor,
    QuestionStatus,
    QuestionTarget,
)
from app.features.casework.infrastructure.models.follow_ups import FollowUpQuestionModel


def to_question(model: FollowUpQuestionModel) -> FollowUpQuestion:
    return FollowUpQuestion(
        id=model.id,
        case_id=model.case_id,
        sequence_no=model.sequence_no,
        question=model.question,
        reason=model.reason,
        answer=model.answer,
        status=QuestionStatus(model.status),
        answered_at=model.answered_at,
        created_at=model.created_at,
        target_field=QuestionTarget(model.target_field) if model.target_field else None,
        target_transaction_ids=tuple(UUID(item) for item in model.target_transaction_ids),
        gap_code=model.gap_code,
        allow_upload=model.allow_upload,
        written_by=QuestionAuthor(model.written_by),
    )


class SqlQuestionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, question: FollowUpQuestion) -> None:
        await self._session.execute(
            insert(FollowUpQuestionModel).values(
                id=question.id,
                case_id=question.case_id,
                sequence_no=question.sequence_no,
                question=question.question,
                reason=question.reason,
                answer=question.answer,
                status=question.status.value,
                answered_at=question.answered_at,
                created_at=question.created_at,
                target_field=question.target_field.value if question.target_field else None,
                target_transaction_ids=[str(item) for item in question.target_transaction_ids],
                gap_code=question.gap_code,
                allow_upload=question.allow_upload,
                written_by=question.written_by.value,
            )
        )

    async def list(self, case_id: UUID) -> list[FollowUpQuestion]:
        statement = (
            select(FollowUpQuestionModel)
            .where(FollowUpQuestionModel.case_id == case_id)
            .order_by(FollowUpQuestionModel.sequence_no)
            .execution_options(populate_existing=True)
        )
        return [to_question(model) for model in (await self._session.execute(statement)).scalars()]

    async def get(self, case_id: UUID, question_id: UUID) -> FollowUpQuestion | None:
        statement = (
            select(FollowUpQuestionModel)
            .where(FollowUpQuestionModel.case_id == case_id, FollowUpQuestionModel.id == question_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_question(model)

    async def save(self, question: FollowUpQuestion) -> FollowUpQuestion:
        await self._session.execute(
            update(FollowUpQuestionModel)
            .where(FollowUpQuestionModel.id == question.id)
            .values(
                answer=question.answer,
                status=question.status.value,
                answered_at=question.answered_at,
            )
            .execution_options(synchronize_session=False)
        )
        refreshed = await self.get(question.case_id, question.id)
        if refreshed is None:
            raise LookupError("question disappeared during save")
        return refreshed
