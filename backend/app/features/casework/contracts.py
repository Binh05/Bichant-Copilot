from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ConfirmedTransactionDto:
    transaction_id: UUID
    direction: str
    amount_vnd: int
    occurred_at: datetime
    counterparty_entity_id: UUID | None


@dataclass(frozen=True, slots=True)
class ConfirmedEntityDto:
    entity_id: UUID
    entity_type: str
    masked_value: str
    roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ActionProgressDto:
    total: int
    pending: int
    done: int
    skipped: int


@dataclass(frozen=True, slots=True)
class ConfirmedCaseDto:
    case_id: UUID
    status: str
    incident_at: datetime | None
    created_at: datetime
    urgent_score: int
    score_version: str
    total_outgoing_vnd: int
    total_incoming_vnd: int
    loss_vnd: int
    transactions: tuple[ConfirmedTransactionDto, ...]
    entities: tuple[ConfirmedEntityDto, ...]
    action_progress: ActionProgressDto
    incident_summary: str | None = None


@dataclass(frozen=True, slots=True)
class ConfirmedCaseCursor:
    created_at: datetime
    case_id: UUID


@dataclass(frozen=True, slots=True)
class ConfirmedCasePage:
    items: tuple[ConfirmedCaseDto, ...]
    next_cursor: ConfirmedCaseCursor | None


@dataclass(frozen=True, slots=True)
class CaseDeletion:
    case_id: UUID
    affected_entity_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class ExpiredCaseDeletion:
    deleted_count: int
    failed_count: int
    affected_entity_ids: tuple[UUID, ...]

@dataclass(frozen=True, slots=True)
class OrphanEntityDeletion:
    deleted_entity_ids: tuple[UUID, ...]
    skipped_entity_ids: tuple[UUID, ...]
    deleted_count: int


@dataclass(frozen=True, slots=True)
class ConfirmedEntitySupportDto:
    entity_id: UUID
    entity_type: str
    masked_value: str
    supporting_case_count: int
    recipient_case_count: int


@dataclass(frozen=True, slots=True)
class EntitySupportReconciliation:
    supported: tuple[ConfirmedEntitySupportDto, ...]
    unsupported_entity_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class GraphCaseDto:
    case_id: UUID
    incident_at: datetime | None
    created_at: datetime
    loss_vnd: int


@dataclass(frozen=True, slots=True)
class GraphEntityDto:
    entity_id: UUID
    entity_type: str
    masked_value: str
    roles: tuple[str, ...]
    supporting_case_count: int
    recipient_case_count: int


@dataclass(frozen=True, slots=True)
class GraphEdgeDto:
    case_id: UUID
    entity_id: UUID
    role: str


@dataclass(frozen=True, slots=True)
class ConfirmedGraphDto:
    anchor_case_id: UUID
    cases: tuple[GraphCaseDto, ...]
    entities: tuple[GraphEntityDto, ...]
    edges: tuple[GraphEdgeDto, ...]
