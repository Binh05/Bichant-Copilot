from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response

from app.core.config import Settings
from app.core.exception_handlers import register_exception_handlers
from app.core.http_headers import SecurityHeadersMiddleware
from app.core.request_id import RequestIdMiddleware
from app.core.security import CredentialRegistry, get_credential_registry
from app.features.investigation.tests.fakes import World
from app.features.investigation.web.dependencies import get_runtime
from app.features.investigation.web.router import router

API_PREFIX = "/api/v1"
ENVELOPE_KEYS = {"success", "data", "error", "meta"}
FULL_TOKEN = "staff-full-token-" + "a" * 32
CONSOLE_TOKEN = "staff-console-token-" + "b" * 32
RISK_TOKEN = "staff-risk-token-" + "c" * 32
APPEAL_TOKEN = "staff-appeal-token-" + "d" * 32
PARTNER_KEY = "partner-test-key-" + "p" * 32
SIGNING_SECRET = "signing-test-secret-" + "g" * 32
FINGERPRINT_SECRET = "fingerprint-test-secret-" + "f" * 32
COMPONENT = "sha256:" + "a" * 64


def build_test_settings() -> Settings:
    return Settings(
        _env_file=None,
        staff_credentials=[
            {
                "key_id": "staff-full",
                "secret": FULL_TOKEN,
                "scopes": ["console:read", "risk:review", "appeal:review"],
            },
            {"key_id": "staff-console", "secret": CONSOLE_TOKEN, "scopes": ["console:read"]},
            {"key_id": "staff-risk", "secret": RISK_TOKEN, "scopes": ["risk:review"]},
            {"key_id": "staff-appeal", "secret": APPEAL_TOKEN, "scopes": ["appeal:review"]},
        ],
        partner_credentials=[{"key_id": "partner-demo", "secret": PARTNER_KEY, "scopes": ["risk:check"]}],
        signing_secret=SIGNING_SECRET,
        entity_fingerprint_secret=FINGERPRINT_SECRET,
    )


def build_app(world: World, settings: Settings | None = None) -> FastAPI:
    active = settings or build_test_settings()
    application = FastAPI()
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(RequestIdMiddleware)
    application.include_router(router, prefix=API_PREFIX)
    register_exception_handlers(application)
    registry = CredentialRegistry(active.staff_credentials, active.partner_credentials)
    application.dependency_overrides[get_runtime] = lambda: world.runtime
    application.dependency_overrides[get_credential_registry] = lambda: registry
    return application


def build_client(world: World, settings: Settings | None = None) -> TestClient:
    return TestClient(build_app(world, settings), raise_server_exceptions=False)


def bearer(token: str = FULL_TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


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


def data_of(response: Response) -> Any:
    body = assert_envelope(response)
    assert body["success"] is True, body
    return body["data"]


def error_code(response: Response) -> str:
    body = assert_envelope(response)
    assert body["success"] is False
    return str(body["error"]["code"])


def collect_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in collect_keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in collect_keys(item)}
    return set()
