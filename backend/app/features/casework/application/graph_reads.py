from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.ports import Repositories
from app.features.casework.application.runtime import Runtime
from app.features.casework.contracts import (
    ConfirmedEntitySupportDto,
    ConfirmedGraphDto,
    EntitySupportReconciliation,
    GraphCaseDto,
    GraphEdgeDto,
    GraphEntityDto,
)
from app.features.casework.domain.records import Transaction
from app.features.casework.domain.states import EntityType
from app.features.casework.domain.support import (
    ENTITY_QUERY_CHUNK,
    FINGERPRINT_BYTES,
    SUPPORTING_CASE_STATUSES,
    EntitySupport,
    SupportCriteria,
    SupportLink,
    summarize_support,
    support_criteria,
)
from app.features.casework.domain.timeline import calculate_totals


def _require_fingerprint(fingerprint: bytes) -> bytes:
    if not isinstance(fingerprint, bytes | bytearray) or len(fingerprint) != FINGERPRINT_BYTES:
        raise AppException(ErrorCode.VALIDATION_ERROR)
    return bytes(fingerprint)


async def _supported_entities(
    repos: Repositories,
    criteria: SupportCriteria,
    entity_ids: Sequence[UUID],
) -> tuple[list[ConfirmedEntitySupportDto], list[UUID]]:
    ordered = list(dict.fromkeys(entity_ids))
    supported: list[ConfirmedEntitySupportDto] = []
    unsupported: list[UUID] = []
    for start in range(0, len(ordered), ENTITY_QUERY_CHUNK):
        chunk = ordered[start : start + ENTITY_QUERY_CHUNK]
        summary = summarize_support(await repos.graph.links_for_entities(chunk, criteria))
        entities = await repos.entities.by_ids(list(summary))
        for entity_id in chunk:
            support = summary.get(entity_id)
            entity = entities.get(entity_id)
            if support is None or entity is None:
                unsupported.append(entity_id)
                continue
            supported.append(
                ConfirmedEntitySupportDto(
                    entity_id=entity_id,
                    entity_type=entity.entity_type.value,
                    masked_value=entity.masked_value,
                    supporting_case_count=support.supporting_case_count,
                    recipient_case_count=support.recipient_case_count,
                )
            )
    return supported, unsupported


async def find_confirmed_bank_account(
    runtime: Runtime,
    fingerprint: bytes,
) -> ConfirmedEntitySupportDto | None:
    wanted = _require_fingerprint(fingerprint)
    criteria = support_criteria(runtime.now())
    async with runtime.transaction() as repos:
        entity = await repos.graph.find_entity(EntityType.BANK_ACCOUNT, wanted)
        if entity is None:
            return None
        supported, _ = await _supported_entities(repos, criteria, [entity.id])
    return supported[0] if supported else None


async def read_entity_support(runtime: Runtime, entity_id: UUID) -> ConfirmedEntitySupportDto | None:
    criteria = support_criteria(runtime.now())
    async with runtime.transaction() as repos:
        supported, _ = await _supported_entities(repos, criteria, [entity_id])
    return supported[0] if supported else None


async def reconcile_entity_support(
    runtime: Runtime,
    entity_ids: Sequence[UUID],
) -> EntitySupportReconciliation:
    criteria = support_criteria(runtime.now())
    async with runtime.transaction() as repos:
        supported, unsupported = await _supported_entities(repos, criteria, entity_ids)
    return EntitySupportReconciliation(
        supported=tuple(supported),
        unsupported_entity_ids=tuple(unsupported),
    )


async def _collect_component(
    repos: Repositories,
    criteria: SupportCriteria,
    anchor_case_id: UUID,
) -> tuple[set[UUID], set[UUID], set[SupportLink]]:
    case_ids = {anchor_case_id}
    entity_ids: set[UUID] = set()
    edges: set[SupportLink] = set()
    frontier = [anchor_case_id]
    while frontier:
        case_links = await repos.graph.links_for_cases(frontier, criteria)
        edges.update(case_links)
        discovered = sorted({link.entity_id for link in case_links} - entity_ids)
        if not discovered:
            break
        entity_ids.update(discovered)
        entity_links = await repos.graph.links_for_entities(discovered, criteria)
        edges.update(entity_links)
        frontier = sorted({link.case_id for link in entity_links} - case_ids)
        case_ids.update(frontier)
    return case_ids, entity_ids, edges


def _loss_by_case(transactions: Sequence[Transaction]) -> dict[UUID, int]:
    grouped: dict[UUID, list[Transaction]] = defaultdict(list)
    for transaction in transactions:
        grouped[transaction.case_id].append(transaction)
    return {case_id: calculate_totals(items).loss_vnd for case_id, items in grouped.items()}


def _entity_node(entity_type: str, masked_value: str, support: EntitySupport) -> GraphEntityDto:
    return GraphEntityDto(
        entity_id=support.entity_id,
        entity_type=entity_type,
        masked_value=masked_value,
        roles=support.roles,
        supporting_case_count=support.supporting_case_count,
        recipient_case_count=support.recipient_case_count,
    )


async def _build_graph(
    repos: Repositories,
    criteria: SupportCriteria,
    anchor_case_id: UUID,
) -> ConfirmedGraphDto:
    case_ids, entity_ids, edges = await _collect_component(repos, criteria, anchor_case_id)
    cases = await repos.graph.cases_by_ids(sorted(case_ids))
    losses = _loss_by_case(await repos.graph.confirmed_transactions(sorted(case_ids)))
    entities = await repos.entities.by_ids(sorted(entity_ids))
    support = summarize_support(edges)
    return ConfirmedGraphDto(
        anchor_case_id=anchor_case_id,
        cases=tuple(
            GraphCaseDto(
                case_id=case.id,
                incident_at=case.incident_at,
                created_at=case.created_at,
                loss_vnd=losses.get(case.id, 0),
            )
            for case in sorted(cases, key=lambda item: (item.created_at, item.id))
        ),
        entities=tuple(
            _entity_node(entity.entity_type.value, entity.masked_value, support[entity.id])
            for entity in sorted(entities.values(), key=lambda item: (item.entity_type.value, item.id))
            if entity.id in support
        ),
        edges=tuple(
            GraphEdgeDto(case_id=link.case_id, entity_id=link.entity_id, role=link.role.value)
            for link in sorted(edges, key=lambda item: (item.case_id, item.entity_id, item.role.value))
        ),
    )


async def read_confirmed_graph(runtime: Runtime, case_id: UUID) -> ConfirmedGraphDto | None:
    now = runtime.now()
    criteria = support_criteria(now)
    async with runtime.transaction() as repos:
        anchors = await repos.graph.cases_by_ids([case_id])
        if (
            not anchors
            or anchors[0].status not in SUPPORTING_CASE_STATUSES
            or anchors[0].expires_at <= now
        ):
            return None
        return await _build_graph(repos, criteria, case_id)


async def read_confirmed_graph_for_entity(runtime: Runtime, entity_id: UUID) -> ConfirmedGraphDto | None:
    criteria = support_criteria(runtime.now())
    async with runtime.transaction() as repos:
        links = await repos.graph.links_for_entities([entity_id], criteria)
        if not links:
            return None
        supporting = await repos.graph.cases_by_ids(sorted({link.case_id for link in links}))
        if not supporting:
            return None
        anchor = min(supporting, key=lambda item: (item.created_at, item.id))
        return await _build_graph(repos, criteria, anchor.id)
