from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from app.features.casework.application.derived_data import (
    confirmed_fields,
    confirmed_transactions,
)
from app.features.casework.application.ports import Repositories
from app.features.casework.application.runtime import Runtime
from app.features.casework.contracts import (
    ActionProgressDto,
    ConfirmedCaseCursor,
    ConfirmedCaseDto,
    ConfirmedCasePage,
    ConfirmedEntityDto,
    ConfirmedTransactionDto,
)
from app.features.casework.domain.field_schemas import clean_text
from app.features.casework.domain.records import Case, ExtractedField
from app.features.casework.domain.states import ActionStatus, CaseStatus
from app.features.casework.domain.timeline import calculate_totals
from app.features.casework.domain.urgency import URGENT_SCORE_VERSION

CONFIRMED_STATUSES = (CaseStatus.CONFIRMED, CaseStatus.READY, CaseStatus.CLOSED)
MAX_PAGE_SIZE = 100
INCIDENT_SUMMARY_KEY = "incident.summary"
SUMMARY_MAX_CHARS = 500


def _confirmed_summary(fields: Sequence[ExtractedField]) -> str | None:
    values = {field.field_key: field.confirmed_value for field in confirmed_fields(fields)}
    value = values.get(INCIDENT_SUMMARY_KEY)
    if not isinstance(value, str):
        return None
    text = clean_text(value, multiline=True)[:SUMMARY_MAX_CHARS].strip()
    return text or None


async def _to_dto(repos: Repositories, case: Case) -> ConfirmedCaseDto:
    transactions = confirmed_transactions(await repos.transactions.list(case.id))
    totals = calculate_totals(transactions)
    roles: dict[UUID, set[str]] = defaultdict(set)
    masked: dict[UUID, tuple[str, str]] = {}
    for linked in await repos.entities.linked(case.id):
        roles[linked.entity.id].add(linked.link.role.value)
        masked[linked.entity.id] = (linked.entity.entity_type.value, linked.entity.masked_value)
    items = await repos.action_items.list(case.id)
    return ConfirmedCaseDto(
        case_id=case.id,
        status=case.status.value,
        incident_at=case.incident_at,
        created_at=case.created_at,
        urgent_score=case.urgent_score,
        score_version=URGENT_SCORE_VERSION,
        total_outgoing_vnd=totals.total_outgoing_vnd,
        total_incoming_vnd=totals.total_incoming_vnd,
        loss_vnd=totals.loss_vnd,
        transactions=tuple(
            ConfirmedTransactionDto(
                transaction_id=item.id,
                direction=item.direction.value,
                amount_vnd=item.amount_vnd,
                occurred_at=item.occurred_at,
                counterparty_entity_id=item.counterparty_entity_id,
            )
            for item in transactions
        ),
        entities=tuple(
            ConfirmedEntityDto(
                entity_id=entity_id,
                entity_type=masked[entity_id][0],
                masked_value=masked[entity_id][1],
                roles=tuple(sorted(entity_roles)),
            )
            for entity_id, entity_roles in roles.items()
        ),
        action_progress=ActionProgressDto(
            total=len(items),
            pending=sum(1 for item in items if item.status is ActionStatus.PENDING),
            done=sum(1 for item in items if item.status is ActionStatus.DONE),
            skipped=sum(1 for item in items if item.status is ActionStatus.SKIPPED),
        ),
        incident_summary=_confirmed_summary(await repos.fields.list(case.id)),
    )


async def list_confirmed_cases(
    runtime: Runtime,
    limit: int,
    after: ConfirmedCaseCursor | None,
) -> ConfirmedCasePage:
    size = min(max(limit, 1), MAX_PAGE_SIZE)
    now = runtime.now()
    async with runtime.transaction() as repos:
        cases = await repos.cases.list_by_status(
            CONFIRMED_STATUSES,
            size + 1,
            (after.created_at, after.case_id) if after else None,
        )
        page = [case for case in cases[:size] if case.expires_at > now]
        items = tuple([await _to_dto(repos, case) for case in page])
    has_more = len(cases) > size
    last = cases[size - 1] if has_more else None
    return ConfirmedCasePage(
        items=items,
        next_cursor=ConfirmedCaseCursor(last.created_at, last.id) if last else None,
    )


async def read_confirmed_case(runtime: Runtime, case_id: UUID) -> ConfirmedCaseDto | None:
    async with runtime.transaction() as repos:
        stored = await repos.cases.load(case_id, lock=False)
        if (
            stored is None
            or stored.case.status not in CONFIRMED_STATUSES
            or stored.case.expires_at <= runtime.now()
        ):
            return None
        return await _to_dto(repos, stored.case)
