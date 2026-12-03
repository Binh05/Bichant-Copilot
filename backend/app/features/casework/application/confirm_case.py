from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.casework.application.access import open_case, require_state
from app.features.casework.application.derived_data import (
    IncidentFacts,
    confirmed_transactions,
    has_claimed_receipt,
    incident_facts,
    sync_action_plan,
    sync_entity_links,
)
from app.features.casework.application.mapping import totals_view
from app.features.casework.application.read_case import build_case_detail
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import ConfirmResult
from app.features.casework.domain.case_policy import CONFIRM_STATES
from app.features.casework.domain.gaps import confirmation_blockers
from app.features.casework.domain.records import CaseEntityLink, Transaction
from app.features.casework.domain.states import CaseStatus, Direction, EntityRole
from app.features.casework.domain.timeline import Totals, calculate_totals
from app.features.casework.domain.urgency import UrgencyInputs, urgent_score


def score_case(
    scored_at: datetime,
    facts: IncidentFacts,
    totals: Totals,
    transactions: Sequence[Transaction],
    links: Sequence[CaseEntityLink],
) -> int:
    return urgent_score(
        UrgencyInputs(
            scored_at=scored_at,
            incident_at=facts.started_at,
            loss_vnd=totals.loss_vnd,
            outgoing_count=sum(
                1 for item in confirmed_transactions(transactions) if item.direction is Direction.OUTGOING
            ),
            has_recipient_entity=any(link.role is EntityRole.RECIPIENT for link in links),
            has_contact_entity=any(link.role is EntityRole.CONTACT for link in links),
        )
    )


async def confirm_case(runtime: Runtime, case_id: UUID, token: str) -> ConfirmResult:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, CONFIRM_STATES)
        fields = await repos.fields.list(case.id)
        questions = await repos.questions.list(case.id)
        blockers = confirmation_blockers(fields, questions)
        if blockers:
            raise AppException(
                ErrorCode.CASE_NOT_CONFIRMABLE,
                details=[
                    ErrorDetail(field=item.field, code=item.code, message=item.message)
                    for item in blockers
                ],
            )
        transactions = await repos.transactions.list(case.id)
        totals = calculate_totals(transactions)
        links = await sync_entity_links(runtime, repos, case.id, fields, transactions)
        action_items = await sync_action_plan(
            runtime,
            repos,
            case.id,
            transactions,
            claimed_receipt=has_claimed_receipt(await repos.evidence.list(case.id)),
        )
        facts = incident_facts(fields, transactions)
        now = runtime.now()
        ready = replace(
            case,
            status=CaseStatus.READY,
            incident_summary=facts.summary,
            incident_at=facts.started_at,
            urgent_score=score_case(now, facts, totals, transactions, links),
            updated_at=now,
        )
        await repos.cases.save(ready)
        return ConfirmResult(
            case=await build_case_detail(repos, ready),
            totals=totals_view(totals),
            action_item_count=len(action_items),
        )
