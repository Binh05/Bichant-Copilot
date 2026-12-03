from datetime import datetime, timedelta
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.security import sign_token, verify_token

APPEAL_REFERENCE_PURPOSE = "risk-appeal-reference"
APPEAL_REFERENCE_PREFIX = "gv_appeal_ref_"
APPEAL_REFERENCE_TTL = timedelta(days=30)
FLAG_CLAIM = "f"


def issue_appeal_reference(flag_id: UUID, flag_expires_at: datetime | None, now: datetime) -> str:
    lifetime = APPEAL_REFERENCE_TTL
    if flag_expires_at is not None:
        lifetime = min(lifetime, flag_expires_at - now)
    ttl_seconds = max(int(lifetime.total_seconds()), 1)
    token = sign_token(
        APPEAL_REFERENCE_PURPOSE,
        {FLAG_CLAIM: str(flag_id)},
        ttl_seconds=ttl_seconds,
        now=now.timestamp(),
    )
    return APPEAL_REFERENCE_PREFIX + token


def read_appeal_reference(reference: str, now: datetime) -> UUID:
    if not reference.startswith(APPEAL_REFERENCE_PREFIX):
        raise AppException(ErrorCode.APPEAL_REFERENCE_INVALID)
    claims = verify_token(
        APPEAL_REFERENCE_PURPOSE,
        reference.removeprefix(APPEAL_REFERENCE_PREFIX),
        now=now.timestamp(),
    )
    if claims is None or set(claims) != {FLAG_CLAIM} or not isinstance(claims[FLAG_CLAIM], str):
        raise AppException(ErrorCode.APPEAL_REFERENCE_INVALID)
    try:
        return UUID(claims[FLAG_CLAIM])
    except ValueError as exc:
        raise AppException(ErrorCode.APPEAL_REFERENCE_INVALID) from exc
