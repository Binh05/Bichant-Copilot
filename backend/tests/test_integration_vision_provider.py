import io
import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from giovang_agent.llm import (
    Budget,
    ConverseRequest,
    ConverseResponse,
    FakeClient,
    tool_reply,
)
from giovang_agent.reader.prompt import READER_TOOL_NAME
from PIL import Image

from app.core.config import Settings
from app.core.exception_handlers import register_exception_handlers
from app.core.request_id import (
    REQUEST_ID_HEADER,
    RequestIdMiddleware,
    current_request_id,
)
from app.core.responses import success_response
from app.platform.llm.client import (
    VisionReader,
    build_vision_provider,
    build_vision_reader,
    get_vision_reader,
)
from app.platform.llm.giovang import GioVangVisionProvider
from app.platform.llm.schemas import VisionImage

CASE_ID = "case-integration"
EVIDENCE_ID = "ev-receipt"
ACCOUNT = "0123456789"
REMOVED_SETTINGS = ("vision_base_url", "vision_api_key", "vision_model")


def receipt_png() -> VisionImage:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 24), "white").save(buffer, format="PNG")
    return VisionImage(evidence_id=EVIDENCE_ID, data=buffer.getvalue(), mime_type="image/png")


def receipt_reading() -> dict[str, Any]:
    return {
        "transactions": [
            {
                "appears_in": [EVIDENCE_ID],
                "direction": {"value": "out", "confidence": "high"},
                "amount_vnd": {"value": 5_000_000, "confidence": "high"},
                "counterparty_account": {"value": ACCOUNT, "confidence": "high"},
                "role": {"value": "scam_transfer", "confidence": "high"},
            }
        ]
    }


def giovang_settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, vision_provider="giovang", **overrides)


def test_giovang_setting_selects_the_library_provider_with_the_configured_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = giovang_settings(vision_timeout_seconds=42)
    assert isinstance(build_vision_provider(configured), GioVangVisionProvider)
    monkeypatch.setattr("app.platform.llm.client.get_settings", lambda: configured)
    get_vision_reader.cache_clear()
    try:
        reader = get_vision_reader()
        assert isinstance(reader._provider, GioVangVisionProvider)
        assert reader._timeout_seconds == 42
    finally:
        get_vision_reader.cache_clear()


def test_settings_default_to_disabled_and_no_longer_carry_provider_credentials() -> None:
    defaults = Settings(_env_file=None)
    assert defaults.vision_provider == "disabled"
    assert defaults.vision_timeout_seconds == 120
    assert build_vision_provider(defaults) is None
    assert not set(REMOVED_SETTINGS) & set(Settings.model_fields)
    legacy = Settings(_env_file=None, vision_api_key="sk-legacy-" + "k" * 32, vision_base_url="https://x.test/v1")
    assert "sk-legacy" not in repr(legacy)


@pytest.mark.parametrize("name", ["openai_compatible", "anthropic", "GIOVANG", "giovang ", "sk-live-provider-123"])
def test_unsupported_provider_names_disable_the_reader_without_logging_the_value(
    name: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    assert build_vision_provider(Settings(_env_file=None, vision_provider=name)) is None
    assert "provider name is not supported" in caplog.text
    assert name.strip() not in caplog.text


def test_http_pipeline_wraps_library_results_and_failures_in_the_envelope(tmp_path: Path) -> None:
    seen_request_ids: list[str | None] = []

    def answer(request: ConverseRequest) -> ConverseResponse:
        seen_request_ids.append(current_request_id.get())
        return tool_reply(READER_TOOL_NAME, receipt_reading())

    budget = Budget(daily_usd=1.0, max_calls_per_case=40, log_path=tmp_path / "u.jsonl")
    working = VisionReader(
        GioVangVisionProvider(client_factory=lambda: FakeClient(answer), budget_factory=lambda: budget),
        5,
    )
    unconfigured = build_vision_reader(giovang_settings())
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.post("/read/{outcome}")
    async def read_receipt(request: Request, outcome: str) -> dict[str, Any]:
        reader = working if outcome == "ok" else unconfigured
        reading = await reader.read_case(CASE_ID, [receipt_png()], frozenset({EVIDENCE_ID}))
        return success_response(request, reading.model_dump(mode="json")).model_dump()

    register_exception_handlers(app)
    client = TestClient(app, raise_server_exceptions=False)
    failed = client.post("/read/missing-key")
    succeeded = client.post("/read/ok")

    assert failed.status_code == 503
    assert failed.headers["content-type"] == "application/json"
    body = failed.json()
    assert set(body) == {"success", "data", "error", "meta"}
    assert body["success"] is False and body["data"] is None
    assert body["error"] == {
        "code": "MODEL_UNAVAILABLE",
        "message": "Dịch vụ đọc chứng cứ tạm thời không sẵn sàng.",
        "details": [],
    }
    assert body["meta"]["request_id"] == failed.headers[REQUEST_ID_HEADER]
    assert "OPENAI_API_KEY" not in failed.text

    assert succeeded.status_code == 200
    row = succeeded.json()["data"]["items"][EVIDENCE_ID]["transactions"][0]
    assert (row["direction"], row["amount_vnd"]) == ("outgoing", 5_000_000)
    assert row["counterparty_account"] == {"account_number": ACCOUNT, "bank_code": None}
    assert seen_request_ids == [succeeded.headers[REQUEST_ID_HEADER]]
