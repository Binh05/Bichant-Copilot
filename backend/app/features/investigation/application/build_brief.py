from collections import defaultdict
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.investigation.application.read_component import read_component
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import (
    BriefDto,
    BriefFactsDto,
    BriefIdentifierDto,
    BriefRequestDto,
    ComponentCaseDto,
    ComponentDto,
)
from app.features.investigation.domain.brief import (
    BriefCase,
    BriefCluster,
    BriefDraft,
    BriefLink,
    brief_text,
    compute_facts,
    link_case_ids,
    outgoing_transfers,
)


async def build_brief(runtime: Runtime, case_id: UUID, component_version: str) -> BriefDto:
    component = await _current_component(runtime, case_id, component_version)
    cluster = BriefCluster(
        anchor_case_id=component.anchor_case_id,
        cases=tuple([await _brief_case(runtime, item) for item in component.cases]),
        links=_brief_links(component),
    )
    draft = await runtime.drafter.draft(cluster, runtime.now())
    await _current_component(runtime, case_id, component_version)
    return _brief(component, draft)


async def _current_component(runtime: Runtime, case_id: UUID, component_version: str) -> ComponentDto:
    component = await read_component(runtime, case_id)
    if component.component_version != component_version:
        raise AppException(ErrorCode.STALE_COMPONENT)
    return component


async def _brief_case(runtime: Runtime, item: ComponentCaseDto) -> BriefCase:
    case = await runtime.casework.confirmed_case(item.case_id)
    if case is None:
        raise AppException(ErrorCode.STALE_COMPONENT)
    transfer_count, last_transfer_at = outgoing_transfers(
        (transaction.direction, transaction.occurred_at) for transaction in case.transactions
    )
    return BriefCase(
        case_id=item.case_id,
        reported_at=case.created_at,
        last_transfer_at=last_transfer_at,
        loss_vnd=item.loss_vnd,
        transfer_count=transfer_count,
    )


def _brief_links(component: ComponentDto) -> tuple[BriefLink, ...]:
    edges: dict[UUID, list[tuple[UUID, str]]] = defaultdict(list)
    for edge in component.edges:
        edges[edge.entity_id].append((edge.case_id, edge.role))
    links = (
        BriefLink(
            entity_id=entity.entity_id,
            entity_type=entity.entity_type,
            masked_value=entity.masked_value,
            case_ids=link_case_ids(entity.entity_type, edges[entity.entity_id]),
        )
        for entity in component.entities
    )
    return tuple(link for link in links if link.case_ids)


def _brief(component: ComponentDto, draft: BriefDraft) -> BriefDto:
    facts = compute_facts(
        (item.loss_vnd for item in component.cases),
        (item.supporting_case_count for item in component.entities),
    )
    text = brief_text(facts, draft)
    identifiers = {
        item.entity_id: BriefIdentifierDto(
            entity_id=item.entity_id,
            entity_type=item.entity_type,
            masked_value=item.masked_value,
        )
        for item in component.entities
    }
    return BriefDto(
        component_version=component.component_version,
        facts=BriefFactsDto(
            case_count=facts.case_count,
            total_confirmed_loss_vnd=facts.total_confirmed_loss_vnd,
            common_entity_count=facts.common_entity_count,
        ),
        summary=text.summary,
        coordination_draft=text.coordination_draft,
        requires_staff_review=True,
        paragraphs=text.paragraphs,
        requests=tuple(
            BriefRequestDto(
                to_bank=request.to_bank,
                paragraphs=request.paragraphs,
                identifiers=tuple(identifiers[entity_id] for entity_id in request.entity_ids if entity_id in identifiers),
            )
            for request in draft.requests
        ),
        drafted_by=text.drafted_by,
    )
