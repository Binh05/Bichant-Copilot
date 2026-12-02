from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response

from app.core.config import Settings
from app.core.exception_handlers import register_exception_handlers
from app.core.http_headers import security_headers_middleware
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.core.request_id import request_id_middleware
from app.core.security import CredentialRegistry, get_credential_registry
from app.features.risk_registry.application.appeal_reference import (
    issue_appeal_reference,
)
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.domain.records import FlagStatus, RiskFlag, RiskLevel
from app.features.risk_registry.tests.fakes import World, build_world
from app.features.risk_registry.web.dependencies import get_runtime
from app.features.risk_registry.web.router import router

API_PREFIX = "/api/v1"
ENVELOPE_KEYS = {"success", "data", "error", "meta"}
PARTNER_KEY = "partner-test-key-" + "p" * 32
OTHER_PARTNER_KEY = "other-partner-key-" + "q" * 32
SIGNING_SECRET = "signing-test-secret-" + "g" * 32
FINGERPRINT_SECRET = "fingerprint-test-secret-" + "f" * 32
ACCOUNT_NUMBER = "970412345678"
BANK_CODE = "VCB"
NORMALIZED_ACCOUNT = f"{BANK_CODE}:{ACCOUNT_NUMBER}"
COMPONENT = "sha256:" + "a" * 64
REVIEWER = "staff-demo"
PUBLIC_CHECK_KEYS = {
    "match",
    "risk_level",
    "decision",
    "reason_codes",
    "message",
    "appeal_reference",
    "checked_at",
    "disclaimer",
}


def build_test_settings() -> Settings:
    return Settings(
        _env_file=None,
        partner_credentials=[
            {"key_id": "partner-demo", "secret": PARTNER_KEY, "scopes": ["risk:check"]},
        ],
        signing_secret=SIGNING_SECRET,
        entity_fingerprint_secret=FINGERPRINT_SECRET,
    )


def build_app(
    world: World,
    settings: Settings,
    limiter: RateLimiter | None = None,
    runtime: Runtime | None = None,
) -> FastAPI:
    application = FastAPI()
    application.middleware("http")(security_headers_middleware)
    application.middleware("http")(request_id_middleware)
    application.include_router(router, prefix=API_PREFIX)
    register_exception_handlers(application)
    registry = CredentialRegistry(settings.staff_credentials, settings.partner_credentials)
    active_runtime = runtime or world.runtime
    application.dependency_overrides[get_runtime] = lambda: active_runtime
    application.dependency_overrides[get_credential_registry] = lambda: registry
    shared_limiter = limiter or RateLimiter()
    application.dependency_overrides[get_rate_limiter] = lambda: shared_limiter
    return application


def build_client(
    world: World,
    settings: Settings,
    limiter: RateLimiter | None = None,
    runtime: Runtime | None = None,
) -> TestClient:
    return TestClient(build_app(world, settings, limiter, runtime), raise_server_exceptions=False)


def assert_envelope(response: Response) -> dict[str, Any]:
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert set(body) == ENVELOPE_KEYS
    assert body["meta"]["request_id"] == response.headers["X-Request-ID"]
    if body["success"]:
        assert body["error"] is None
    else:
        assert body["data"] is None
        assert set(body["error"]) == {"code", "message", "details"}
    return body


def error_code(response: Response) -> str:
    body = assert_envelope(response)
    assert body["success"] is False
    return str(body["error"]["code"])


def check_account(
    client: TestClient,
    account_number: str = ACCOUNT_NUMBER,
    bank_code: str = BANK_CODE,
    *,
    key: str | None = PARTNER_KEY,
) -> Response:
    headers = {} if key is None else {"X-API-Key": key}
    return client.post(
        f"{API_PREFIX}/risk-checks/accounts",
        json={"account_number": account_number, "bank_code": bank_code},
        headers=headers,
    )


def submit_appeal(
    client: TestClient,
    reference: str,
    *,
    email: str = "Owner@Example.com",
    statement: str = "Tôi là chủ tài khoản và đề nghị xem xét lại cảnh báo.",
    key: str | None = "appeal-key-0001",
) -> Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(
        f"{API_PREFIX}/appeals",
        json={"appeal_reference": reference, "contact_email": email, "statement": statement},
        headers=headers,
    )


def seed_flag(
    world: World,
    entity_id: UUID,
    *,
    status: FlagStatus = FlagStatus.APPROVED,
    risk_level: RiskLevel = RiskLevel.HIGH,
    reasons: tuple[str, ...] = ("MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"),
    expires_at_offset: timedelta | None = timedelta(days=30),
    supporting_case_count: int = 3,
    approved_offset: timedelta = timedelta(0),
) -> RiskFlag:
    now = world.clock()
    approved = status in {FlagStatus.APPROVED, FlagStatus.REVOKED}
    flag = RiskFlag(
        id=uuid4(),
        entity_id=entity_id,
        risk_level=risk_level,
        reason_codes=reasons,
        supporting_case_count=supporting_case_count,
        status=status,
        approved_by="staff-demo" if approved else None,
        approved_at=now + approved_offset if approved else None,
        expires_at=None if expires_at_offset is None else now + expires_at_offset,
        review_note=None,
        reviewed_by=None,
        reviewed_at=None,
        created_at=now,
        updated_at=now,
        version=1,
    )
    world.store.state.flags[flag.id] = flag
    return flag


def reference_for(world: World, flag: RiskFlag) -> str:
    return issue_appeal_reference(flag.id, flag.expires_at, world.clock())


def approved_account_world() -> tuple[World, UUID, RiskFlag]:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    flag = seed_flag(world, entity_id)
    return world, entity_id, flag
