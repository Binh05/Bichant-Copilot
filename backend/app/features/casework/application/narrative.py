from collections.abc import Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import (
    invalid_value,
    open_case,
    require_state,
)
from app.features.casework.application.action_items import ordered_views
from app.features.casework.application.derived_data import (
    confirmed_transactions,
    has_claimed_receipt,
    sync_action_drafts,
)
from app.features.casework.application.ports import Repositories
from app.features.casework.application.review_state import (
    refresh_review_state,
    reject_competing_values,
)
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import NarrativeResult
from app.features.casework.domain.action_plan import NarrativePlan
from app.features.casework.domain.case_policy import REVIEW_STATES, UPLOAD_STATES
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import validate_confirmed_value
from app.features.casework.domain.records import Case, ExtractedField, Transaction
from app.features.casework.domain.states import CaseStatus, FieldStatus

NARRATIVE_FIELD_KEY = "incident.summary"
NARRATIVE_STATES = UPLOAD_STATES
EMPTY_RESULT = NarrativeResult(items=(), activity=(), planned_by=None)


@dataclass(frozen=True, slots=True)
class PlanningInput:
    case: Case
    story: str
    transactions: tuple[Transaction, ...]
    claimed_receipt: bool


def _versions(transactions: Sequence[Transaction]) -> frozenset[tuple[UUID, int]]:
    return frozenset((item.id, item.version) for item in transactions)


def _story(content: str) -> str:
    try:
        return validate_confirmed_value(NARRATIVE_FIELD_KEY, content)
    except InvalidValue as exc:
        raise invalid_value("content", exc) from exc


async def _adopt_story(runtime: Runtime, repos: Repositories, case: Case, story: str) -> None:
    now = runtime.now()
    existing = await repos.fields.list(case.id)
    adopted = ExtractedField(
        id=runtime.new_id(),
        case_id=case.id,
        evidence_id=None,
        field_key=NARRATIVE_FIELD_KEY,
        raw_value=story,
        confidence=None,
        status=FieldStatus.CONFIRMED,
        confirmed_value=story,
        confirmed_at=now,
        created_at=now,
        updated_at=now,
        version=1,
    )
    await repos.fields.add_many([adopted])
    await reject_competing_values(repos, existing, adopted)


async def _save_story(runtime: Runtime, case_id: UUID, token: str, content: str) -> PlanningInput | None:
    story = _story(content)
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, NARRATIVE_STATES)
        await _adopt_story(runtime, repos, case, story)
        if case.status in REVIEW_STATES:
            await refresh_review_state(runtime, repos, case)
            return None
        if case.status is not CaseStatus.READY:
            return None
        ready = replace(case, incident_summary=story, updated_at=runtime.now())
        await repos.cases.save(ready)
        return PlanningInput(
            case=ready,
            story=story,
            transactions=tuple(confirmed_transactions(await repos.transactions.list(case.id))),
            claimed_receipt=has_claimed_receipt(await repos.evidence.list(case.id)),
        )


async def _apply_plan(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    planned: PlanningInput,
    plan: NarrativePlan,
) -> NarrativeResult:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        current = confirmed_transactions(await repos.transactions.list(case.id))
        if case.status is not CaseStatus.READY or _versions(current) != _versions(planned.transactions):
            raise AppException(ErrorCode.STALE_RESOURCE)
        items = await sync_action_drafts(runtime, repos, case.id, plan.drafts)
        return NarrativeResult(
            items=ordered_views(items, runtime.now()),
            activity=plan.activity,
            planned_by=plan.planned_by,
        )


async def submit_narrative(runtime: Runtime, case_id: UUID, token: str, content: str) -> NarrativeResult:
    planned = await _save_story(runtime, case_id, token, content)
    if planned is None:
        return EMPTY_RESULT
    plan = await runtime.planner.narrative_plan(
        planned.case,
        planned.transactions,
        claimed_receipt=planned.claimed_receipt,
        story=planned.story,
        now=runtime.now(),
    )
    return await _apply_plan(runtime, case_id, token, planned, plan)
