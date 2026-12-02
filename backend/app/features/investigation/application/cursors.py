from datetime import datetime
from uuid import UUID

from app.core.security import sign_token, verify_token
from app.features.investigation.application.errors import invalid_cursor

CURSOR_TTL_SECONDS = 3600
QUEUE_PURPOSE = "console-queue-cursor"
FLAG_PURPOSE = "console-flag-cursor"
APPEAL_PURPOSE = "console-appeal-cursor"
QUEUE_POSITION_SIZE = 5


def encode_position(purpose: str, fingerprint: str, position: list[int | str]) -> str:
    return sign_token(purpose, {"f": fingerprint, "p": position}, ttl_seconds=CURSOR_TTL_SECONDS)


def decode_position(purpose: str, fingerprint: str, token: str | None) -> list[object] | None:
    if token is None:
        return None
    claims = verify_token(purpose, token)
    if claims is None or claims.get("f") != fingerprint or not isinstance(claims.get("p"), list):
        raise invalid_cursor()
    return claims["p"]


def encode_queue_cursor(fingerprint: str, key: tuple[int, int, int, int, str]) -> str:
    return encode_position(QUEUE_PURPOSE, fingerprint, list(key))


def decode_queue_cursor(fingerprint: str, token: str | None) -> tuple[int, int, int, int, str] | None:
    position = decode_position(QUEUE_PURPOSE, fingerprint, token)
    if position is None:
        return None
    if len(position) != QUEUE_POSITION_SIZE:
        raise invalid_cursor()
    score, null_flag, incident, created, case_id = position
    numbers = (score, null_flag, incident, created)
    if any(isinstance(item, bool) or not isinstance(item, int) for item in numbers) or not isinstance(case_id, str):
        raise invalid_cursor()
    return (score, null_flag, incident, created, case_id)


def encode_time_cursor(purpose: str, fingerprint: str, created_at: datetime, item_id: UUID) -> str:
    return encode_position(purpose, fingerprint, [created_at.isoformat(), str(item_id)])


def decode_time_cursor(purpose: str, fingerprint: str, token: str | None) -> tuple[datetime, UUID] | None:
    position = decode_position(purpose, fingerprint, token)
    if position is None:
        return None
    if len(position) != 2 or not all(isinstance(item, str) for item in position):
        raise invalid_cursor()
    try:
        created_at = datetime.fromisoformat(str(position[0]))
        item_id = UUID(str(position[1]))
    except ValueError as error:
        raise invalid_cursor() from error
    if created_at.tzinfo is None:
        raise invalid_cursor()
    return created_at, item_id
