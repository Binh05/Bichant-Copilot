import io
import logging
from typing import Any

import pytest
from fastapi import FastAPI
from giovang_agent.llm import FakeClient, tool_reply
from PIL import Image

from app.core.exception_handlers import register_exception_handlers
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.core.request_id import RequestIdMiddleware
from app.features.safety import service
from app.features.safety.router import router

API_PREFIX = "/api/v1"
ENVELOPE_KEYS = {"success", "data", "error", "meta"}
VERDICT_TOOL = "submit_verdict"
SAFETY_LOGGER = "app.features.safety"
RESULT_KEYS = {
    "risk_level",
    "matched_patterns",
    "reasons",
    "recommended_actions",
    "wrong_transfer_guidance",
    "disclaimer",
    "advice",
    "categories",
    "guidance",
    "sources",
    "checked_by",
}
SOURCE_KEYS = {"org", "label", "title", "url", "published"}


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


def answer_with(monkeypatch: pytest.MonkeyPatch, *verdicts: dict[str, Any]) -> FakeClient:
    fake = FakeClient(*(tool_reply(VERDICT_TOOL, verdict) for verdict in verdicts))
    monkeypatch.setattr(service, "checker_client", lambda: fake)
    return fake


def image_bytes(image_format: str = "PNG", size: tuple[int, int] = (64, 48)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, format=image_format)
    return buffer.getvalue()


def fallback_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == SAFETY_LOGGER and record.levelno == logging.WARNING
    ]
