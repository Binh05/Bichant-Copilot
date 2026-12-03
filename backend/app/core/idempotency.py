import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.config import get_settings
from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail

IDEMPOTENCY_HEADER = "Idempotency-Key"

_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_SCOPE_DOMAIN = b"idempotency-scope:v1:"
_REQUEST_DOMAIN = b"idempotency-request:v1:"

_LOCK_SQL = text("SELECT pg_advisory_xact_lock(:lock_key)")
_PURGE_SCOPE_SQL = text(
    "DELETE FROM idempotency_keys WHERE scope_hash = :scope_hash AND expires_at <= now()"
)
_SELECT_SQL = text(
    "SELECT request_hash, response_status, response_body "
    "FROM idempotency_keys WHERE scope_hash = :scope_hash"
)
_INSERT_SQL = text(
    "INSERT INTO idempotency_keys "
    "(scope_hash, request_hash, response_status, response_body, expires_at) "
    "VALUES (:scope_hash, :request_hash, :response_status, :response_body, "
    "now() + CAST(:ttl_seconds AS integer) * interval '1 second')"
).bindparams(bindparam("response_body", type_=JSONB))
_PURGE_EXPIRED_SQL = text("DELETE FROM idempotency_keys WHERE expires_at <= now()")


@dataclass(frozen=True, slots=True)
class StoredResponse:
    status_code: int
    body: Any


@dataclass(frozen=True, slots=True)
class IdempotencyClaim:
    scope_hash: bytes
    request_hash: bytes
    replay: StoredResponse | None


def parse_idempotency_key(value: str | None) -> str | None:
    if value is None:
        return None
    if not _KEY_PATTERN.fullmatch(value):
        raise AppException(
            code=ErrorCode.INVALID_REQUEST,
            details=[
                ErrorDetail(
                    field=IDEMPOTENCY_HEADER,
                    code=ErrorCode.INVALID_REQUEST.value,
                    message="Idempotency key không đúng định dạng.",
                )
            ],
        )
    return value


def get_idempotency_key(request: Request) -> str | None:
    return parse_idempotency_key(request.headers.get(IDEMPOTENCY_HEADER))


def require_idempotency_key(request: Request) -> str:
    key = get_idempotency_key(request)
    if key is None:
        raise AppException(
            code=ErrorCode.INVALID_REQUEST,
            details=[
                ErrorDetail(
                    field=IDEMPOTENCY_HEADER,
                    code=ErrorCode.INVALID_REQUEST.value,
                    message="Thiếu Idempotency-Key.",
                )
            ],
        )
    return key


def hash_idempotency_scope(principal: str, method: str, path: str, key: str) -> bytes:
    material = f"{principal}\x00{method.upper()}\x00{path}\x00{key}"
    return hashlib.sha256(_SCOPE_DOMAIN + material.encode("utf-8")).digest()


def hash_request_payload(payload: Any) -> bytes:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(_REQUEST_DOMAIN + canonical.encode("ascii")).digest()


def _advisory_lock_key(scope_hash: bytes) -> int:
    return int.from_bytes(scope_hash[:8], "big", signed=True)


async def claim_idempotency(
    session: AsyncSession,
    *,
    principal: str,
    method: str,
    path: str,
    key: str,
    payload: Any,
) -> IdempotencyClaim:
    scope_hash = hash_idempotency_scope(principal, method, path, key)
    request_hash = hash_request_payload(payload)
    try:
        await session.execute(_LOCK_SQL, {"lock_key": _advisory_lock_key(scope_hash)})
        await session.execute(_PURGE_SCOPE_SQL, {"scope_hash": scope_hash})
        existing = (await session.execute(_SELECT_SQL, {"scope_hash": scope_hash})).first()
    except SQLAlchemyError as exc:
        raise AppException(code=ErrorCode.DATABASE_UNAVAILABLE) from exc
    if existing is None:
        return IdempotencyClaim(scope_hash=scope_hash, request_hash=request_hash, replay=None)
    if bytes(existing.request_hash) != request_hash:
        raise AppException(code=ErrorCode.IDEMPOTENCY_KEY_REUSED)
    return IdempotencyClaim(
        scope_hash=scope_hash,
        request_hash=request_hash,
        replay=StoredResponse(status_code=existing.response_status, body=existing.response_body),
    )


async def record_idempotent_response(
    session: AsyncSession,
    claim: IdempotencyClaim,
    status_code: int,
    body: Any,
) -> None:
    try:
        await session.execute(
            _INSERT_SQL,
            {
                "scope_hash": claim.scope_hash,
                "request_hash": claim.request_hash,
                "response_status": status_code,
                "response_body": body,
                "ttl_seconds": get_settings().idempotency_ttl_seconds,
            },
        )
    except SQLAlchemyError as exc:
        raise AppException(code=ErrorCode.DATABASE_UNAVAILABLE) from exc


async def purge_expired_idempotency(session: AsyncSession) -> int:
    try:
        result = await session.execute(_PURGE_EXPIRED_SQL)
    except SQLAlchemyError as exc:
        raise AppException(code=ErrorCode.DATABASE_UNAVAILABLE) from exc
    return result.rowcount
