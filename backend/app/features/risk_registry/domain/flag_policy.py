from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.features.risk_registry.domain.errors import (
    InvalidTransition,
    InvalidValue,
    Reason,
)
from app.features.risk_registry.domain.reasons import (
    parse_reason_codes,
    unsupported_reasons,
)
from app.features.risk_registry.domain.records import FlagStatus, RiskFlag, RiskLevel

SYSTEM_REVIEWER = "system:support-reconciliation"
SYSTEM_REVOKE_NOTE = "SUPPORT_REMOVED"


def parse_risk_level(value: object) -> RiskLevel:
    if not isinstance(value, str) or value not in {level.value for level in RiskLevel}:
        raise InvalidValue(Reason.RISK_LEVEL_INVALID)
    return RiskLevel(value)


def parse_flag_status(value: object) -> FlagStatus:
    if not isinstance(value, str) or value not in {status.value for status in FlagStatus}:
        raise InvalidValue(Reason.STATUS_INVALID)
    return FlagStatus(value)


def require_future_expiry(expires_at: datetime | None, now: datetime) -> None:
    if expires_at is not None and (expires_at.tzinfo is None or expires_at <= now):
        raise InvalidValue(Reason.EXPIRY_NOT_IN_FUTURE)


def is_active(flag: RiskFlag, now: datetime) -> bool:
    if flag.status is FlagStatus.PENDING:
        return True
    return flag.status is FlagStatus.APPROVED and (flag.expires_at is None or flag.expires_at > now)


def was_ever_public(flag: RiskFlag) -> bool:
    return flag.approved_at is not None


def new_pending_flag(
    *,
    flag_id: UUID,
    entity_id: UUID,
    risk_level: RiskLevel,
    reason_codes: tuple[str, ...],
    supporting_case_count: int,
    recipient_case_count: int,
    expires_at: datetime | None,
    now: datetime,
) -> RiskFlag:
    codes = parse_reason_codes(reason_codes)
    require_future_expiry(expires_at, now)
    if supporting_case_count <= 0:
        raise InvalidValue(Reason.NO_SUPPORTING_CASES)
    if unsupported_reasons(codes, supporting_case_count, recipient_case_count):
        raise InvalidValue(Reason.REASON_CODE_UNSUPPORTED)
    return RiskFlag(
        id=flag_id,
        entity_id=entity_id,
        risk_level=risk_level,
        reason_codes=codes,
        supporting_case_count=supporting_case_count,
        status=FlagStatus.PENDING,
        approved_by=None,
        approved_at=None,
        expires_at=expires_at,
        review_note=None,
        reviewed_by=None,
        reviewed_at=None,
        created_at=now,
        updated_at=now,
        version=1,
    )


def require_pending(flag: RiskFlag) -> None:
    if flag.status is not FlagStatus.PENDING:
        raise InvalidTransition(Reason.FLAG_NOT_PENDING)


def require_approved(flag: RiskFlag) -> None:
    if flag.status is not FlagStatus.APPROVED:
        raise InvalidTransition(Reason.FLAG_NOT_APPROVED)


def approve(
    flag: RiskFlag,
    *,
    supporting_case_count: int,
    recipient_case_count: int,
    reviewer: str,
    note: str | None,
    now: datetime,
) -> RiskFlag:
    require_pending(flag)
    parse_reason_codes(flag.reason_codes)
    require_future_expiry(flag.expires_at, now)
    if supporting_case_count <= 0:
        raise InvalidValue(Reason.NO_SUPPORTING_CASES)
    if unsupported_reasons(flag.reason_codes, supporting_case_count, recipient_case_count):
        raise InvalidValue(Reason.REASON_CODE_UNSUPPORTED)
    return replace(
        flag,
        status=FlagStatus.APPROVED,
        supporting_case_count=supporting_case_count,
        approved_by=reviewer,
        approved_at=now,
        review_note=note,
        reviewed_by=reviewer,
        reviewed_at=now,
    )


def reject(flag: RiskFlag, *, reviewer: str, reason: str, now: datetime) -> RiskFlag:
    require_pending(flag)
    return replace(
        flag,
        status=FlagStatus.REJECTED,
        review_note=reason,
        reviewed_by=reviewer,
        reviewed_at=now,
    )


def revoke(flag: RiskFlag, *, reviewer: str, reason: str, now: datetime) -> RiskFlag:
    require_approved(flag)
    return replace(
        flag,
        status=FlagStatus.REVOKED,
        review_note=reason,
        reviewed_by=reviewer,
        reviewed_at=now,
    )


def revoke_unsupported(flag: RiskFlag, now: datetime) -> RiskFlag:
    return revoke(flag, reviewer=SYSTEM_REVIEWER, reason=SYSTEM_REVOKE_NOTE, now=now)
