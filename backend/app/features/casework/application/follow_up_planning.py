from collections.abc import Sequence

from app.features.casework.application.ports import Repositories
from app.features.casework.application.review_state import refresh_review_state
from app.features.casework.application.runtime import Runtime
from app.features.casework.domain.case_policy import REVIEW_STATES
from app.features.casework.domain.gaps import (
    QuestionDraft,
    QuestionInputs,
    accepted_drafts,
    next_sequence_numbers,
)
from app.features.casework.domain.records import Case, FollowUpQuestion
from app.features.casework.domain.states import MAX_FOLLOW_UP_QUESTIONS, QuestionStatus


async def question_inputs(repos: Repositories, case: Case) -> QuestionInputs | None:
    if case.status not in REVIEW_STATES:
        return None
    questions = await repos.questions.list(case.id)
    if len(questions) >= MAX_FOLLOW_UP_QUESTIONS:
        return None
    transactions = await repos.transactions.list(case.id)
    if not transactions:
        return None
    return QuestionInputs(
        case=case,
        transactions=tuple(transactions),
        evidence=tuple(await repos.evidence.list(case.id)),
        fields=tuple(await repos.fields.list(case.id)),
        questions=tuple(questions),
    )


async def choose_drafts(runtime: Runtime, inputs: QuestionInputs | None) -> tuple[QuestionDraft, ...]:
    if inputs is None:
        return ()
    return await runtime.chooser.choose(inputs, now=runtime.now())


async def store_drafts(
    runtime: Runtime,
    repos: Repositories,
    case: Case,
    drafts: Sequence[QuestionDraft],
) -> Case:
    if case.status not in REVIEW_STATES:
        return case
    if drafts:
        questions = await repos.questions.list(case.id)
        known = frozenset(item.id for item in await repos.transactions.list(case.id))
        accepted = accepted_drafts(drafts, questions, known)
        now = runtime.now()
        for number, draft in zip(next_sequence_numbers(questions, len(accepted)), accepted, strict=False):
            await repos.questions.add(
                FollowUpQuestion(
                    id=runtime.new_id(),
                    case_id=case.id,
                    sequence_no=number,
                    question=draft.question,
                    reason=draft.reason,
                    answer=None,
                    status=QuestionStatus.PENDING,
                    answered_at=None,
                    created_at=now,
                    target_field=draft.target_field,
                    target_transaction_ids=draft.transaction_ids,
                    gap_code=draft.gap_code,
                    allow_upload=draft.allow_upload,
                    written_by=draft.written_by,
                )
            )
    return await refresh_review_state(runtime, repos, case)
