from typing import Any

from fastapi import FastAPI

from app.core.exception_handlers import register_exception_handlers
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.core.request_id import RequestIdMiddleware
from app.features.safety.router import router

API_PREFIX = "/api/v1"
ENVELOPE_KEYS = {"success", "data", "error", "meta"}


def build_safety_app(limiter: RateLimiter | None = None) -> FastAPI:
    application = FastAPI()
    isolated_limiter = limiter or RateLimiter()
    application.dependency_overrides[get_rate_limiter] = lambda: isolated_limiter
    application.include_router(router, prefix=API_PREFIX)
    register_exception_handlers(application)
    application.middleware_stack = RequestIdMiddleware(application.build_middleware_stack())
    return application


def assert_envelope(response: Any) -> dict[str, Any]:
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
