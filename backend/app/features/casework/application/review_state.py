from collections.abc import Sequence
from dataclasses import replace

from app.features.casework.application.ports import Repositories
from app.features.casework.application.runtime import Runtime
from app.features.casework.domain.gaps import (
    SINGLE_VALUE_KEYS,
    plan_questions,
    resolve_conflicts,
)
from app.features.casework.domain.records import Case, ExtractedField, FollowUpQuestion
from app.features.casework.domain.states import CaseStatus, FieldStatus, QuestionStatus


async def refresh_review_state(runtime: Runtime, repos: Repositories, case: Case) -> Case:
    fields = await repos.fields.list(case.id)
    changes = resolve_conflicts(fields)
    if changes:
        for field in fields:
            if field.id in changes:
                await repos.fields.save(replace(field, status=changes[field.id]))
        fields = await repos.fields.list(case.id)
    questions = await repos.questions.list(case.id)
    now = runtime.now()
    for draft in plan_questions(fields, questions):
        await repos.questions.add(
            FollowUpQuestion(
                id=runtime.new_id(),
                case_id=case.id,
                sequence_no=draft.sequence_no,
                question=draft.question,
                reason=draft.reason,
                answer=None,
                status=QuestionStatus.PENDING,
                answered_at=None,
                created_at=now,
            )
        )
    questions = await repos.questions.list(case.id)
    pending = any(question.status is QuestionStatus.PENDING for question in questions)
    updated = replace(
        case,
        status=CaseStatus.NEEDS_FOLLOWUP if pending else CaseStatus.NEEDS_REVIEW,
        updated_at=now,
    )
    await repos.cases.save(updated)
    return updated


async def reject_competing_values(
    repos: Repositories,
    fields: Sequence[ExtractedField],
    adopted: ExtractedField,
) -> None:
    if adopted.field_key not in SINGLE_VALUE_KEYS:
        return
    for field in fields:
        if (
            field.id != adopted.id
            and field.field_key == adopted.field_key
            and field.status is not FieldStatus.REJECTED
        ):
            await repos.fields.save(
                replace(field, status=FieldStatus.REJECTED, confirmed_value=None, confirmed_at=None)
            )


async def move_case(repos: Repositories, case: Case, status: CaseStatus, runtime: Runtime) -> Case:
    if status is case.status:
        return case
    updated = replace(case, status=status, updated_at=runtime.now())
    await repos.cases.save(updated)
    return updated
