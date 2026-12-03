import secrets
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.features.risk_registry.domain.errors import (
    InvalidTransition,
    InvalidValue,
    Reason,
)
from app.features.risk_registry.domain.records import Appeal, AppealStatus

RECEIPT_PREFIX = "GV-APL-"
RECEIPT_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
RECEIPT_LENGTH = 8
MAX_PAGE_SIZE = 100


def generate_receipt() -> str:
    suffix = "".join(secrets.choice(RECEIPT_ALPHABET) for _ in range(RECEIPT_LENGTH))
    return RECEIPT_PREFIX + suffix


def parse_appeal_status(value: object) -> AppealStatus:
    if not isinstance(value, str) or value not in {status.value for status in AppealStatus}:
        raise InvalidValue(Reason.STATUS_INVALID)
    return AppealStatus(value)


def parse_page_size(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MAX_PAGE_SIZE:
        raise InvalidValue(Reason.LIMIT_INVALID)
    return value


def new_open_appeal(
    *,
    appeal_id: UUID,
    flag_id: UUID,
    receipt: str,
    contact_email: str,
    statement: str,
    now: datetime,
) -> Appeal:
    return Appeal(
        id=appeal_id,
        risk_flag_id=flag_id,
        receipt=receipt,
        contact_email=contact_email,
        statement=statement,
        status=AppealStatus.OPEN,
        resolution_note=None,
        created_at=now,
        updated_at=now,
        resolved_at=None,
        version=1,
    )


def require_open(appeal: Appeal) -> None:
    if appeal.status is not AppealStatus.OPEN:
        raise InvalidTransition(Reason.APPEAL_NOT_OPEN)


def resolve(appeal: Appeal, *, note: str, now: datetime) -> Appeal:
    require_open(appeal)
    return replace(appeal, status=AppealStatus.RESOLVED, resolution_note=note, resolved_at=now)


def reject(appeal: Appeal, *, note: str, now: datetime) -> Appeal:
    require_open(appeal)
    return replace(appeal, status=AppealStatus.REJECTED, resolution_note=note, resolved_at=now)
