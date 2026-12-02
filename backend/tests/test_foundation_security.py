import hashlib
import logging
import sys
import time
from pathlib import Path
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from foundation_support import (
    PARTNER_KEY,
    STAFF_READ_ONLY_TOKEN,
    STAFF_TOKEN,
    build_settings,
)
from pydantic import ValidationError

from app.core.config import PartnerScope, Settings, StaffScope
from app.core.exception_handlers import register_exception_handlers
from app.core.exceptions import AppException, ErrorCode
from app.core.http_headers import SecurityHeadersMiddleware
from app.core.logging import RedactionFilter, redact
from app.core.rate_limit import (
    RateLimiter,
    RateLimitPolicy,
    get_rate_limiter,
    limit_public,
)
from app.core.request_id import RequestIdMiddleware, current_request_id
from app.core.responses import ApiResponse, success_response
from app.core.security import (
    CASE_TOKEN_PREFIX,
    CredentialRegistry,
    Principal,
    entity_fingerprint,
    generate_case_token,
    get_credential_registry,
    hash_case_token,
    require_case_token,
    require_partner,
    require_staff,
    sign_token,
    verify_case_token,
    verify_token,
)


def build_app(settings: Settings, limiter: RateLimiter | None = None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIdMiddleware)
    registry = CredentialRegistry(settings.staff_credentials, settings.partner_credentials)
    app.dependency_overrides[get_credential_registry] = lambda: registry
    if limiter is not None:
        app.dependency_overrides[get_rate_limiter] = lambda: limiter

    @app.get("/staff/read", response_model=ApiResponse[dict[str, str]])
    async def staff_read(
        request: Request,
        principal: Annotated[Principal, Depends(require_staff(StaffScope.CONSOLE_READ))],
    ) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"key_id": principal.key_id})

    @app.get("/staff/review", response_model=ApiResponse[dict[str, str]])
    async def staff_review(
        request: Request,
        principal: Annotated[Principal, Depends(require_staff(StaffScope.RISK_REVIEW))],
    ) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"key_id": principal.key_id})

    @app.get("/partner/check", response_model=ApiResponse[dict[str, str]])
    async def partner_check(
        request: Request,
        principal: Annotated[Principal, Depends(require_partner(PartnerScope.RISK_CHECK))],
    ) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"key_id": principal.key_id})

    @app.get("/case/token", response_model=ApiResponse[dict[str, bool]])
    async def case_token(
        request: Request,
        token: str = Depends(require_case_token),
    ) -> ApiResponse[dict[str, bool]]:
        return success_response(request, {"received": bool(token)})

    @app.get(
        "/public/limited",
        response_model=ApiResponse[dict[str, str]],
        dependencies=[Depends(limit_public("public-test"))],
    )
    async def public_limited(request: Request) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"status": "ok"})

    register_exception_handlers(app)
    return app


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_staff_credential_success_returns_principal_key_id(foundation_settings: Settings) -> None:
    client = TestClient(build_app(foundation_settings))
    response = client.get("/staff/read", headers=bearer(STAFF_TOKEN))
    assert response.status_code == 200
    assert response.json()["data"] == {"key_id": "staff-demo"}
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_staff_missing_credential_returns_challenge(foundation_settings: Settings) -> None:
    client = TestClient(build_app(foundation_settings))
    response = client.get("/staff/read")
    body = response.json()
    assert response.status_code == 401
    assert body["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert set(body) == {"success", "data", "error", "meta"}


def test_staff_invalid_credential_does_not_echo_secret(foundation_settings: Settings) -> None:
    client = TestClient(build_app(foundation_settings))
    presented = "wrong-token-value-" + "x" * 24
    response = client.get("/staff/read", headers=bearer(presented))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIAL"
    assert presented not in response.text
    assert STAFF_TOKEN not in response.text


@pytest.mark.parametrize("header", ["Basic abc", "Bearer", "Bearer ", "token only"])
def test_staff_malformed_authorization_is_invalid(
    foundation_settings: Settings,
    header: str,
) -> None:
    client = TestClient(build_app(foundation_settings))
    response = client.get("/staff/read", headers={"Authorization": header})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIAL"


def test_staff_scope_is_enforced(foundation_settings: Settings) -> None:
    client = TestClient(build_app(foundation_settings))
    forbidden = client.get("/staff/review", headers=bearer(STAFF_READ_ONLY_TOKEN))
    allowed = client.get("/staff/review", headers=bearer(STAFF_TOKEN))
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "INSUFFICIENT_SCOPE"
    assert allowed.status_code == 200


def test_partner_key_success_missing_invalid_and_scope(foundation_settings: Settings) -> None:
    client = TestClient(build_app(foundation_settings))
    ok = client.get("/partner/check", headers={"X-API-Key": PARTNER_KEY})
    missing = client.get("/partner/check")
    invalid = client.get("/partner/check", headers={"X-API-Key": "nope" * 10})
    assert ok.status_code == 200
    assert ok.json()["data"] == {"key_id": "partner-demo"}
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert invalid.status_code == 401
    assert invalid.json()["error"]["code"] == "INVALID_CREDENTIAL"


def test_staff_and_partner_credentials_are_not_interchangeable(
    foundation_settings: Settings,
) -> None:
    client = TestClient(build_app(foundation_settings))
    partner_as_staff = client.get("/staff/read", headers=bearer(PARTNER_KEY))
    staff_as_partner = client.get("/partner/check", headers={"X-API-Key": STAFF_TOKEN})
    assert partner_as_staff.json()["error"]["code"] == "INVALID_CREDENTIAL"
    assert staff_as_partner.json()["error"]["code"] == "INVALID_CREDENTIAL"


def test_case_token_dependency_distinguishes_missing_and_malformed(
    foundation_settings: Settings,
) -> None:
    client = TestClient(build_app(foundation_settings))
    missing = client.get("/case/token")
    malformed = client.get("/case/token", headers=bearer("not-a-case-token"))
    valid = client.get("/case/token", headers=bearer(generate_case_token()))
    assert missing.status_code == 401
    assert malformed.status_code == 404
    assert malformed.json()["error"]["code"] == "CASE_NOT_FOUND"
    assert valid.status_code == 200


def test_case_token_hash_is_domain_separated_and_verifiable() -> None:
    token = generate_case_token()
    digest = hash_case_token(token)
    assert token.startswith(CASE_TOKEN_PREFIX)
    assert len(token) >= len(CASE_TOKEN_PREFIX) + 43
    assert digest != hashlib.sha256(token.encode()).digest()
    assert digest == hashlib.sha256(b"case-token:v1:" + token.encode()).digest()
    assert verify_case_token(token, digest)
    assert verify_case_token(token, memoryview(digest).tobytes())
    assert not verify_case_token(token + "x", digest)
    assert not verify_case_token(generate_case_token(), digest)
    assert generate_case_token() != generate_case_token()


def test_settings_have_no_hard_coded_database_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_HOST", "DATABASE_USER", "DATABASE_URL", "DATABASE_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings(_env_file=None)
    assert defaults.database_host == ""
    assert defaults.database_user == ""
    with pytest.raises(RuntimeError):
        _ = defaults.sqlalchemy_database_url


def test_env_example_loads_and_contains_no_real_endpoint() -> None:
    example = Path(__file__).parents[1] / ".env.example"
    loaded = Settings(_env_file=example)
    assert loaded.signing_secret is None
    assert loaded.staff_credentials == []
    assert loaded.database_host == "YOUR_DATABASE_HOST"
    assert "supabase" not in example.read_text(encoding="utf-8").lower()


def test_settings_reject_shared_or_short_credentials() -> None:
    shared = "shared-secret-" + "z" * 32
    with pytest.raises(ValidationError):
        build_settings(
            staff_credentials=[{"key_id": "staff-a", "secret": shared, "scopes": ["console:read"]}],
            partner_credentials=[{"key_id": "partner-a", "secret": shared, "scopes": ["risk:check"]}],
        )
    with pytest.raises(ValidationError):
        build_settings(
            staff_credentials=[{"key_id": "staff-a", "secret": "short", "scopes": ["console:read"]}],
        )
    with pytest.raises(ValidationError):
        build_settings(
            staff_credentials=[
                {"key_id": "staff-a", "secret": "q" * 40, "scopes": ["risk:check"]},
            ],
        )
    with pytest.raises(ValidationError):
        build_settings(
            partner_credentials=[
                {"key_id": "partner-a", "secret": "q" * 40, "scopes": ["console:read"]},
            ],
        )


def test_settings_validation_error_does_not_reveal_secret() -> None:
    secret = "dup-secret-" + "d" * 32
    with pytest.raises(ValidationError) as captured:
        build_settings(
            staff_credentials=[
                {"key_id": "staff-a", "secret": secret, "scopes": ["console:read"]},
                {"key_id": "staff-b", "secret": secret, "scopes": ["console:read"]},
            ],
        )
    assert secret not in str(captured.value)


def test_signed_token_round_trip_tamper_expiry_and_purpose(foundation_settings: Settings) -> None:
    token = sign_token("appeal-reference", {"flag": "abc"}, ttl_seconds=60)
    assert verify_token("appeal-reference", token) == {"flag": "abc"}
    assert verify_token("cursor", token) is None
    payload, signature = token.split(".")
    assert verify_token("appeal-reference", payload + "." + signature[:-2] + "AA") is None
    assert verify_token("appeal-reference", "garbage") is None
    assert verify_token("appeal-reference", "é." + signature) is None
    expired = sign_token("appeal-reference", {"flag": "abc"}, ttl_seconds=1, now=time.time() - 100)
    assert verify_token("appeal-reference", expired) is None
    forever = sign_token("cursor", {"after": 1})
    assert verify_token("cursor", forever) == {"after": 1}


def test_signing_and_fingerprint_require_configured_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unconfigured = build_settings(signing_secret=None, entity_fingerprint_secret=None)
    monkeypatch.setattr("app.core.security.get_settings", lambda: unconfigured)
    with pytest.raises(AppException) as signing:
        sign_token("cursor", {})
    with pytest.raises(AppException) as fingerprint:
        entity_fingerprint("VCB:970412345678")
    assert signing.value.code == ErrorCode.SERVICE_UNAVAILABLE
    assert fingerprint.value.code == ErrorCode.SERVICE_UNAVAILABLE


def test_entity_fingerprint_is_keyed_and_deterministic(foundation_settings: Settings) -> None:
    first = entity_fingerprint("VCB:970412345678")
    assert first == entity_fingerprint("VCB:970412345678")
    assert first != entity_fingerprint("VCB:970412345679")
    assert first != hashlib.sha256(b"VCB:970412345678").digest()
    assert len(first) == 32


def test_rate_limiter_enforces_burst_refill_and_isolation() -> None:
    now = [0.0]
    limiter = RateLimiter(clock=lambda: now[0])
    policy = RateLimitPolicy(per_minute=60, burst=3)
    for _ in range(3):
        limiter.consume("check", "10.0.0.1", policy)
    with pytest.raises(AppException) as captured:
        limiter.consume("check", "10.0.0.1", policy)
    assert captured.value.code == ErrorCode.RATE_LIMITED
    assert captured.value.headers["Retry-After"] == "1"
    limiter.consume("check", "10.0.0.2", policy)
    limiter.consume("other", "10.0.0.1", policy)
    now[0] += 1.0
    limiter.consume("check", "10.0.0.1", policy)


def test_rate_limit_dependency_returns_429_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    tight = build_settings(public_rate_limit_per_minute=1, public_rate_limit_burst=1)
    monkeypatch.setattr("app.core.rate_limit.get_settings", lambda: tight)
    client = TestClient(build_app(tight, RateLimiter()))
    first = client.get("/public/limited")
    second = client.get("/public/limited")
    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "RATE_LIMITED"
    assert int(second.headers["Retry-After"]) >= 1


def test_redaction_masks_credentials_accounts_contacts_and_urls() -> None:
    sample = (
        "token=abc123 Bearer abcDEF123.xyz gv_case_AbCdEf-123 "
        "acct 970412345678 phone +84 912 345 678 mail owner@example.com "
        "url https://files.example/files/secret.token?x=1"
    )
    cleaned = redact(sample)
    for leaked in (
        "abc123",
        "abcDEF123",
        "gv_case_AbCdEf",
        "970412345678",
        "912 345 678",
        "owner@example.com",
        "files.example",
    ):
        assert leaked not in cleaned


def test_redaction_filter_drops_traceback_and_attaches_request_id() -> None:
    try:
        raise RuntimeError("password=hunter2 for 970412345678")
    except RuntimeError:
        exc_info = sys.exc_info()
    record = logging.LogRecord(
        "t", logging.ERROR, __file__, 1, "failed for %s", ("owner@example.com",), exc_info
    )
    record.detail = "Bearer abcdef123456"
    record.count = 3
    reset = current_request_id.set("req_contextvalue")
    try:
        RedactionFilter().filter(record)
    finally:
        current_request_id.reset(reset)
    assert "owner@example.com" not in record.getMessage()
    assert record.exc_info is None
    assert record.exception_type == "RuntimeError"
    assert "abcdef123456" not in record.detail
    assert record.count == 3
    assert record.request_id == "req_contextvalue"
