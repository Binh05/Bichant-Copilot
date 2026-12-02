from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from app.features.casework.api import ConfirmedCaseDto, ConfirmedGraphDto
from app.features.investigation.contracts import (
    AppealViewDto,
    CaseActionProgressDto,
    CaseDetailDto,
    CaseEntityDto,
    CaseTotalsDto,
    CaseTransactionDto,
    ComponentCaseDto,
    ComponentDto,
    ComponentEdgeDto,
    ComponentEntityDto,
    QueueItemDto,
    RiskFlagViewDto,
)
from app.features.investigation.domain.component_version import (
    CaseNode,
    EdgeNode,
    EntityNode,
    canonical_order,
    compute_version,
)
from app.features.investigation.domain.queue_order import clamp_score
from app.features.risk_registry.api import AppealDto, RiskFlagDto


def _entity_order(entity: CaseEntityDto) -> tuple[str, str]:
    return entity.entity_type, str(entity.entity_id)


def _case_entities(case: ConfirmedCaseDto) -> tuple[CaseEntityDto, ...]:
    return tuple(
        sorted(
            (
                CaseEntityDto(
                    entity_id=item.entity_id,
                    entity_type=item.entity_type,
                    masked_value=item.masked_value,
                    roles=tuple(sorted(item.roles)),
                )
                for item in case.entities
            ),
            key=_entity_order,
        )
    )


def to_queue_item(case: ConfirmedCaseDto, pending_entity_ids: frozenset[UUID]) -> QueueItemDto:
    entities = _case_entities(case)
    return QueueItemDto(
        case_id=case.case_id,
        status=case.status,
        urgent_score=clamp_score(case.urgent_score),
        incident_at=case.incident_at,
        loss_vnd=case.loss_vnd,
        entity_count=len(entities),
        masked_entities=tuple(item.masked_value for item in entities),
        pending_risk_review=any(item.entity_id in pending_entity_ids for item in entities),
    )


def to_case_detail(case: ConfirmedCaseDto) -> CaseDetailDto:
    return CaseDetailDto(
        case_id=case.case_id,
        status=case.status,
        urgent_score=clamp_score(case.urgent_score),
        score_version=case.score_version,
        incident_at=case.incident_at,
        created_at=case.created_at,
        totals=CaseTotalsDto(
            total_outgoing_vnd=case.total_outgoing_vnd,
            total_incoming_vnd=case.total_incoming_vnd,
            loss_vnd=case.loss_vnd,
        ),
        timeline=tuple(
            CaseTransactionDto(
                transaction_id=item.transaction_id,
                direction=item.direction,
                amount_vnd=item.amount_vnd,
                occurred_at=item.occurred_at,
                counterparty_entity_id=item.counterparty_entity_id,
            )
            for item in sorted(case.transactions, key=lambda item: (item.occurred_at, str(item.transaction_id)))
        ),
        entities=_case_entities(case),
        action_progress=CaseActionProgressDto(
            total=case.action_progress.total,
            pending=case.action_progress.pending,
            done=case.action_progress.done,
            skipped=case.action_progress.skipped,
        ),
    )


def to_component(graph: ConfirmedGraphDto, computed_at: datetime) -> ComponentDto:
    cases, entities, edges = canonical_order(
        [
            CaseNode(case_id=item.case_id, loss_vnd=item.loss_vnd, incident_at=item.incident_at)
            for item in graph.cases
        ],
        [
            EntityNode(
                entity_id=item.entity_id,
                entity_type=item.entity_type,
                masked_value=item.masked_value,
                supporting_case_count=item.supporting_case_count,
                recipient_case_count=item.recipient_case_count,
                roles=tuple(item.roles),
            )
            for item in graph.entities
        ],
        [EdgeNode(case_id=item.case_id, entity_id=item.entity_id, role=item.role) for item in graph.edges],
    )
    return ComponentDto(
        anchor_case_id=graph.anchor_case_id,
        computed_at=computed_at,
        component_version=compute_version(cases, entities, edges),
        case_count=len(cases),
        entity_count=len(entities),
        cases=tuple(
            ComponentCaseDto(case_id=item.case_id, loss_vnd=item.loss_vnd, incident_at=item.incident_at)
            for item in cases
        ),
        entities=tuple(
            ComponentEntityDto(
                entity_id=item.entity_id,
                entity_type=item.entity_type,
                masked_value=item.masked_value,
                supporting_case_count=item.supporting_case_count,
                recipient_case_count=item.recipient_case_count,
                roles=item.roles,
            )
            for item in entities
        ),
        edges=tuple(ComponentEdgeDto(case_id=item.case_id, entity_id=item.entity_id, role=item.role) for item in edges),
    )

def to_flag_view(flag: RiskFlagDto, entities: Mapping[UUID, tuple[str, str]]) -> RiskFlagViewDto:
    described = entities.get(flag.entity_id)
    return RiskFlagViewDto(
        flag_id=flag.flag_id,
        entity_id=flag.entity_id,
        entity_type=None if described is None else described[0],
        masked_value=None if described is None else described[1],
        risk_level=flag.risk_level,
        reason_codes=tuple(flag.reason_codes),
        supporting_case_count=flag.supporting_case_count,
        status=flag.status,
        approved_by=flag.approved_by,
        approved_at=flag.approved_at,
        expires_at=flag.expires_at,
        review_note=flag.review_note,
        reviewed_by=flag.reviewed_by,
        reviewed_at=flag.reviewed_at,
        created_at=flag.created_at,
        updated_at=flag.updated_at,
        etag=flag.etag,
    )


def to_appeal_view(appeal: AppealDto) -> AppealViewDto:
    return AppealViewDto(
        appeal_id=appeal.appeal_id,
        risk_flag_id=appeal.risk_flag_id,
        receipt=appeal.receipt,
        contact_email=appeal.contact_email,
        statement=appeal.statement,
        status=appeal.status,
        resolution_note=appeal.resolution_note,
        created_at=appeal.created_at,
        updated_at=appeal.updated_at,
        resolved_at=appeal.resolved_at,
        etag=appeal.etag,
    )
