from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FlagStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"


class AppealStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class RiskFlag:
    id: UUID
    entity_id: UUID
    risk_level: RiskLevel
    reason_codes: tuple[str, ...]
    supporting_case_count: int
    status: FlagStatus
    approved_by: str | None
    approved_at: datetime | None
    expires_at: datetime | None
    review_note: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int


@dataclass(frozen=True, slots=True)
class Appeal:
    id: UUID
    risk_flag_id: UUID
    receipt: str
    contact_email: str
    statement: str
    status: AppealStatus
    resolution_note: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    version: int
