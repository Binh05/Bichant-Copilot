from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AccountRiskCheckDto:
    match: bool
    risk_level: str
    decision: str
    reason_codes: tuple[str, ...]
    message: str
    appeal_reference: str | None
    checked_at: datetime
    disclaimer: str


@dataclass(frozen=True, slots=True)
class AppealReceiptDto:
    appeal_id: UUID
    receipt: str
    status: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SubmitAppealCommand:
    appeal_reference: str
    contact_email: str
    statement: str


@dataclass(frozen=True, slots=True)
class RequestIdempotency:
    key: str
    principal: str
    method: str
    path: str


@dataclass(frozen=True, slots=True)
class RiskFlagDto:
    flag_id: UUID
    entity_id: UUID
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
    version: int
    etag: str


@dataclass(frozen=True, slots=True)
class RiskFlagCursor:
    created_at: datetime
    flag_id: UUID


@dataclass(frozen=True, slots=True)
class RiskFlagPage:
    items: tuple[RiskFlagDto, ...]
    next_cursor: RiskFlagCursor | None


@dataclass(frozen=True, slots=True)
class CreateRiskFlagCommand:
    entity_id: UUID
    risk_level: str
    reason_codes: Sequence[str]
    expires_at: datetime | None
    component_version: str
    current_component_version: str
    requested_by: str


@dataclass(frozen=True, slots=True)
class FlagDecisionCommand:
    flag_id: UUID
    if_match: str | None
    reviewer: str
    note: str | None


@dataclass(frozen=True, slots=True)
class AppealDto:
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
    version: int
    etag: str


@dataclass(frozen=True, slots=True)
class AppealCursor:
    created_at: datetime
    appeal_id: UUID


@dataclass(frozen=True, slots=True)
class AppealPage:
    items: tuple[AppealDto, ...]
    next_cursor: AppealCursor | None


@dataclass(frozen=True, slots=True)
class AppealDecisionCommand:
    appeal_id: UUID
    if_match: str | None
    reviewer: str
    resolution_note: str


@dataclass(frozen=True, slots=True)
class AppealResolutionDto:
    appeal: AppealDto
    flag: RiskFlagDto | None


@dataclass(frozen=True, slots=True)
class RiskReconciliationDto:
    revoked_flag_ids: tuple[UUID, ...]
    orphan_entity_ids: tuple[UUID, ...]
