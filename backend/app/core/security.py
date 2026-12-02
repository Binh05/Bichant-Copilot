import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import Depends
from starlette.requests import Request

from app.core.config import (
    McpCredentialConfig,
    PartnerCredentialConfig,
    PartnerScope,
    StaffCredentialConfig,
    StaffScope,
    get_settings,
)
from app.core.exceptions import AppException, ErrorCode

CASE_TOKEN_PREFIX = "gv_case_"
PARTNER_KEY_HEADER = "X-API-Key"

_CASE_TOKEN_DOMAIN = b"case-token:v1:"
_STAFF_TOKEN_DOMAIN = b"staff-token:v1:"
_PARTNER_KEY_DOMAIN = b"partner-key:v1:"
_MCP_KEY_DOMAIN = b"mcp-key:v1:"
_FINGERPRINT_DOMAIN = b"entity-fingerprint:v1:"
_SIGNED_TOKEN_DOMAIN = b"signed-token:v1:"
_MAX_CREDENTIAL_LENGTH = 512
_CASE_TOKEN_BYTES = 32

CredentialKind = Literal["staff", "partner", "mcp"]


def _digest(domain: bytes, value: str) -> bytes:
    return hashlib.sha256(domain + value.encode("utf-8")).digest()


def generate_case_token() -> str:
    return CASE_TOKEN_PREFIX + secrets.token_urlsafe(_CASE_TOKEN_BYTES)


def hash_case_token(token: str) -> bytes:
    return _digest(_CASE_TOKEN_DOMAIN, token)


def verify_case_token(token: str, expected_hash: bytes) -> bool:
    return hmac.compare_digest(hash_case_token(token), bytes(expected_hash))


def is_well_formed_case_token(token: str) -> bool:
    return (
        token.startswith(CASE_TOKEN_PREFIX)
        and len(token) <= _MAX_CREDENTIAL_LENGTH
        and token.isascii()
        and token.isprintable()
    )


def _require_secret(name: Literal["signing_secret", "entity_fingerprint_secret"]) -> bytes:
    secret = getattr(get_settings(), name)
    if secret is None:
        raise AppException(code=ErrorCode.SERVICE_UNAVAILABLE)
    return secret.get_secret_value().encode("utf-8")


def entity_fingerprint(normalized_value: str) -> bytes:
    key = _require_secret("entity_fingerprint_secret")
    return hmac.new(
        key,
        _FINGERPRINT_DOMAIN + normalized_value.encode("utf-8"),
        hashlib.sha256,
    ).digest()


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _sign(purpose: str, payload_segment: str) -> str:
    message = _SIGNED_TOKEN_DOMAIN + purpose.encode("utf-8") + b"." + payload_segment.encode("ascii")
    return _b64encode(hmac.new(_require_secret("signing_secret"), message, hashlib.sha256).digest())


def sign_token(
    purpose: str,
    claims: Mapping[str, Any],
    ttl_seconds: int | None = None,
    now: float | None = None,
) -> str:
    issued_at = int(time.time() if now is None else now)
    payload = {
        "p": purpose,
        "c": dict(claims),
        "e": None if ttl_seconds is None else issued_at + ttl_seconds,
    }
    payload_segment = _b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    return f"{payload_segment}.{_sign(purpose, payload_segment)}"


def verify_token(
    purpose: str,
    token: str,
    now: float | None = None,
) -> dict[str, Any] | None:
    if len(token) > 4096 or not token.isascii() or token.count(".") != 1:
        return None
    payload_segment, signature = token.split(".")
    if not hmac.compare_digest(_sign(purpose, payload_segment), signature):
        return None
    try:
        payload = json.loads(_b64decode(payload_segment))
    except (binascii.Error, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("p") != purpose:
        return None
    expires_at = payload.get("e")
    current = time.time() if now is None else now
    if expires_at is not None and (not isinstance(expires_at, int) or current >= expires_at):
        return None
    claims = payload.get("c")
    return claims if isinstance(claims, dict) else None


@dataclass(frozen=True, slots=True)
class Principal:
    key_id: str
    kind: CredentialKind
    scopes: frozenset[str]


@dataclass(frozen=True, slots=True)
class _RegisteredCredential:
    digest: bytes
    principal: Principal


def _register(
    domain: bytes,
    kind: CredentialKind,
    configs: Sequence[StaffCredentialConfig | PartnerCredentialConfig | McpCredentialConfig],
) -> list[_RegisteredCredential]:
    return [
        _RegisteredCredential(
            digest=_digest(domain, config.secret.get_secret_value()),
            principal=Principal(
                key_id=config.key_id,
                kind=kind,
                scopes=frozenset(str(scope) for scope in config.scopes),
            ),
        )
        for config in configs
    ]


class CredentialRegistry:
    def __init__(
        self,
        staff: Sequence[StaffCredentialConfig],
        partner: Sequence[PartnerCredentialConfig],
        mcp: Sequence[McpCredentialConfig] = (),
    ) -> None:
        self._staff = _register(_STAFF_TOKEN_DOMAIN, "staff", staff)
        self._partner = _register(_PARTNER_KEY_DOMAIN, "partner", partner)
        self._mcp = _register(_MCP_KEY_DOMAIN, "mcp", mcp)

    def authenticate_staff(self, presented: str) -> Principal | None:
        return self._match(_STAFF_TOKEN_DOMAIN, self._staff, presented)

    def authenticate_partner(self, presented: str) -> Principal | None:
        return self._match(_PARTNER_KEY_DOMAIN, self._partner, presented)

    def authenticate_mcp(self, presented: str) -> Principal | None:
        return self._match(_MCP_KEY_DOMAIN, self._mcp, presented)

    @staticmethod
    def _match(
        domain: bytes,
        registered: Sequence[_RegisteredCredential],
        presented: str,
    ) -> Principal | None:
        if len(presented) > _MAX_CREDENTIAL_LENGTH:
            return None
        presented_digest = _digest(domain, presented)
        matched: Principal | None = None
        for credential in registered:
            if hmac.compare_digest(credential.digest, presented_digest):
                matched = credential.principal
        return matched


@lru_cache
def get_credential_registry() -> CredentialRegistry:
    current = get_settings()
    return CredentialRegistry(
        current.staff_credentials,
        current.partner_credentials,
        current.mcp_credentials,
    )


def _bearer_value(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if header is None:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


def _authenticate(
    presented: str | None,
    authenticator: Callable[[str], Principal | None],
    challenge: dict[str, str] | None,
) -> Principal:
    if presented is None:
        raise AppException(code=ErrorCode.AUTHENTICATION_REQUIRED, headers=challenge)
    principal = authenticator(presented) if presented else None
    if principal is None:
        raise AppException(code=ErrorCode.INVALID_CREDENTIAL, headers=challenge)
    return principal


def _ensure_scope(principal: Principal, scope: str) -> Principal:
    if scope not in principal.scopes:
        raise AppException(code=ErrorCode.INSUFFICIENT_SCOPE)
    return principal


def require_staff(scope: StaffScope) -> Callable[..., Principal]:
    def dependency(
        request: Request,
        registry: Annotated[CredentialRegistry, Depends(get_credential_registry)],
    ) -> Principal:
        principal = _authenticate(
            _bearer_value(request),
            registry.authenticate_staff,
            {"WWW-Authenticate": "Bearer"},
        )
        return _ensure_scope(principal, scope)

    return dependency


def require_partner(scope: PartnerScope = PartnerScope.RISK_CHECK) -> Callable[..., Principal]:
    def dependency(
        request: Request,
        registry: Annotated[CredentialRegistry, Depends(get_credential_registry)],
    ) -> Principal:
        principal = _authenticate(
            request.headers.get(PARTNER_KEY_HEADER),
            registry.authenticate_partner,
            None,
        )
        return _ensure_scope(principal, scope)

    return dependency


def require_case_token(request: Request) -> str:
    presented = _bearer_value(request)
    if presented is None:
        raise AppException(
            code=ErrorCode.AUTHENTICATION_REQUIRED,
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not is_well_formed_case_token(presented):
        raise AppException(code=ErrorCode.CASE_NOT_FOUND)
    return presented
