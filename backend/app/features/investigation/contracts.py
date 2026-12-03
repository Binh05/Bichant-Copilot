from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class QueueItemDto:
    case_id: UUID
    status: str
    urgent_score: int
    incident_at: datetime | None
    loss_vnd: int
    entity_count: int
    masked_entities: tuple[str, ...]
    pending_risk_review: bool


@dataclass(frozen=True, slots=True)
class QueuePageDto:
    items: tuple[QueueItemDto, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class CaseTotalsDto:
    total_outgoing_vnd: int
    total_incoming_vnd: int
    loss_vnd: int


@dataclass(frozen=True, slots=True)
class CaseTransactionDto:
    transaction_id: UUID
    direction: str
    amount_vnd: int
    occurred_at: datetime
    counterparty_entity_id: UUID | None


@dataclass(frozen=True, slots=True)
class CaseEntityDto:
    entity_id: UUID
    entity_type: str
    masked_value: str
    roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CaseActionProgressDto:
    total: int
    pending: int
    done: int
    skipped: int


@dataclass(frozen=True, slots=True)
class CaseDetailDto:
    case_id: UUID
    status: str
    urgent_score: int
    score_version: str
    incident_at: datetime | None
    created_at: datetime
    totals: CaseTotalsDto
    timeline: tuple[CaseTransactionDto, ...]
    entities: tuple[CaseEntityDto, ...]
    action_progress: CaseActionProgressDto


@dataclass(frozen=True, slots=True)
class ComponentCaseDto:
    case_id: UUID
    loss_vnd: int
    incident_at: datetime | None


@dataclass(frozen=True, slots=True)
class ComponentEntityDto:
    entity_id: UUID
    entity_type: str
    masked_value: str
    supporting_case_count: int
    recipient_case_count: int
    roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ComponentEdgeDto:
    case_id: UUID
    entity_id: UUID
    role: str


@dataclass(frozen=True, slots=True)
class ComponentDto:
    anchor_case_id: UUID
    computed_at: datetime
    component_version: str
    case_count: int
    entity_count: int
    cases: tuple[ComponentCaseDto, ...]
    entities: tuple[ComponentEntityDto, ...]
    edges: tuple[ComponentEdgeDto, ...]


@dataclass(frozen=True, slots=True)
class BriefFactsDto:
    case_count: int
    total_confirmed_loss_vnd: int
    common_entity_count: int


@dataclass(frozen=True, slots=True)
class BriefIdentifierDto:
    entity_id: UUID
    entity_type: str
    masked_value: str


@dataclass(frozen=True, slots=True)
class BriefRequestDto:
    to_bank: str | None
    paragraphs: tuple[str, ...]
    identifiers: tuple[BriefIdentifierDto, ...]


@dataclass(frozen=True, slots=True)
class BriefDto:
    component_version: str
    facts: BriefFactsDto
    summary: str
    coordination_draft: str
    requires_staff_review: bool
    paragraphs: tuple[str, ...]
    requests: tuple[BriefRequestDto, ...]
    drafted_by: str


@dataclass(frozen=True, slots=True)
class CreateFlagInput:
    entity_id: UUID
    risk_level: str
    reason_codes: tuple[str, ...]
    expires_at: datetime | None
    component_version: str


@dataclass(frozen=True, slots=True)
class IdempotencyInput:
    key: str
    method: str
    path: str


@dataclass(frozen=True, slots=True)
class RiskFlagViewDto:
    flag_id: UUID
    entity_id: UUID
    entity_type: str | None
    masked_value: str | None
    risk_level: str
    reason_codes: tuple[str, ...]
    supporting_case_count: int
    status: str
    approved_by: str | None
    approved_at: datetime | None
    expires_at: datetime | None
    review_note: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    etag: str


@dataclass(frozen=True, slots=True)
class RiskFlagPageDto:
    items: tuple[RiskFlagViewDto, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AppealViewDto:
    appeal_id: UUID
    risk_flag_id: UUID
    receipt: str
    contact_email: str
    statement: str
    status: str
    resolution_note: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    etag: str


@dataclass(frozen=True, slots=True)
class AppealPageDto:
    items: tuple[AppealViewDto, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AppealResolutionViewDto:
    appeal: AppealViewDto
    flag: RiskFlagViewDto | None
