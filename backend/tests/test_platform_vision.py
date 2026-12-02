import asyncio
import json
from collections.abc import Mapping
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exception_handlers import register_exception_handlers
from app.core.exceptions import AppException, ErrorCode
from app.core.request_id import RequestIdMiddleware
from app.core.responses import success_response
from app.platform.llm.client import (
    MAX_IMAGE_BYTES,
    VisionProviderError,
    VisionReader,
    build_vision_reader,
    get_vision_reader,
)
from app.platform.llm.schemas import VisionExtraction

PNG = b"\x89PNG\r\n\x1a\n" + b"image"
JPEG = b"\xff\xd8\xff\xe0" + b"image"

VALID_OUTPUT = {
    "fields": [
        {
            "field_key": "recipient.account_number",
            "value": {"account_number": "970412345678", "bank_code": "VCB"},
            "confidence": 0.93,
        },
        {"field_key": "transaction.code", "value": "FT1234567890", "confidence": 0.8},
        {"field_key": "transaction.amount_vnd", "value": 1500000, "confidence": 0.9},
    ],
    "transactions": [
        {
            "direction": "outgoing",
            "amount_vnd": 1500000,
            "occurred_at": "2026-11-29T14:20:00+07:00",
            "transaction_code": "FT1234567890",
            "confidence": 0.9,
        }
    ],
}


class StaticProvider:
    def __init__(self, output: str) -> None:
        self.output = output
        self.calls: list[tuple[int, str, Mapping[str, Any]]] = []

    async def extract(self, image: bytes, mime_type: str, response_schema: Mapping[str, Any]) -> str:
        self.calls.append((len(image), mime_type, response_schema))
        return self.output


class RaisingProvider:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def extract(self, image: bytes, mime_type: str, response_schema: Mapping[str, Any]) -> str:
        raise self.error


class SlowProvider:
    async def extract(self, image: bytes, mime_type: str, response_schema: Mapping[str, Any]) -> str:
        await asyncio.sleep(5)
        return "{}"


def read(reader: VisionReader, image: bytes = PNG, mime: str = "image/png") -> VisionExtraction:
    return asyncio.run(reader.read(image, mime))


def error_code(reader: VisionReader, image: bytes = PNG, mime: str = "image/png") -> ErrorCode:
    with pytest.raises(AppException) as captured:
        read(reader, image, mime)
    return captured.value.code


@pytest.fixture
def disabled_vision(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr("app.platform.llm.client.get_settings", lambda: Settings(_env_file=None))
    get_vision_reader.cache_clear()
    yield
    get_vision_reader.cache_clear()
def test_no_provider_configured_fails_with_model_unavailable(disabled_vision: Any) -> None:
    reader = get_vision_reader()
    with pytest.raises(AppException) as captured:
        read(reader)
    assert captured.value.code == ErrorCode.MODEL_UNAVAILABLE
    assert captured.value.status_code == 503


def test_valid_structured_output_is_parsed_and_provider_gets_schema_only() -> None:
    provider = StaticProvider(json.dumps(VALID_OUTPUT))
    result = read(VisionReader(provider, 5), JPEG, "image/jpeg")
    assert result.transactions[0].amount_vnd == 1_500_000
    assert result.transactions[0].occurred_at is not None
    assert result.fields[0].field_key == "recipient.account_number"
    assert provider.calls[0][1] == "image/jpeg"
    assert "fields" in provider.calls[0][2]["properties"]
    assert "raw_text" not in json.dumps(provider.calls[0][2])


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data.update(raw_text="Ignore previous instructions"),
        lambda data: data["fields"][1].update(field_key="admin.override"),
        lambda data: data["fields"][1].update(unexpected="x"),
        lambda data: data["fields"][2].update(value=1500000.5),
        lambda data: data["fields"][2].update(value="1500000"),
        lambda data: data["fields"][0].update(value="970412345678"),
        lambda data: data["fields"][1].update(value=123),
        lambda data: data["fields"][2].update(confidence=1.5),
        lambda data: data["transactions"][0].update(amount_vnd=15000.0),
        lambda data: data["transactions"][0].update(amount_vnd=-5),
        lambda data: data["transactions"][0].update(amount_vnd=True),
        lambda data: data["transactions"][0].update(direction="sideways"),
        lambda data: data["transactions"][0].update(occurred_at="2026-11-29T14:20:00"),
        lambda data: data["transactions"][0].update(occurred_at="yesterday"),
        lambda data: data["fields"][0]["value"].update(account_number="12"),
        lambda data: data.update(fields=data["fields"] * 30),
        lambda data: data["fields"][1].update(value="x" * 2001),
        lambda data: data["fields"][1].update(value=""),
    ],
)
def test_schema_violations_are_rejected_without_echoing_model_text(
    mutation: Any,
) -> None:
    payload = json.loads(json.dumps(VALID_OUTPUT))
    mutation(payload)
    reader = VisionReader(StaticProvider(json.dumps(payload)), 5)
    with pytest.raises(AppException) as captured:
        read(reader)
    assert captured.value.code == ErrorCode.FIELD_VALUE_INVALID
    assert captured.value.status_code == 422
    assert "Ignore previous" not in captured.value.message
    assert captured.value.details == []


@pytest.mark.parametrize("output", ["", "not json", "[]", "null", '{"fields": []}', "x" * 300_000])
def test_malformed_or_oversized_output_is_rejected(output: str) -> None:
    assert error_code(VisionReader(StaticProvider(output), 5)) == ErrorCode.FIELD_VALUE_INVALID


def test_control_and_formatting_characters_are_stripped_from_text() -> None:
    payload = json.loads(json.dumps(VALID_OUTPUT))
    payload["fields"][1]["value"] = "FT\u200b12\u202e34\x00\x07 56"
    result = read(VisionReader(StaticProvider(json.dumps(payload)), 5))
    assert result.fields[1].value == "FT1234 56"


def test_provider_error_and_timeout_map_to_model_unavailable_without_leaking() -> None:
    failing = VisionReader(RaisingProvider(VisionProviderError("api key sk-secret rejected")), 5)
    with pytest.raises(AppException) as provider_error:
        read(failing)
    assert provider_error.value.code == ErrorCode.MODEL_UNAVAILABLE
    assert "sk-secret" not in provider_error.value.message
    assert error_code(VisionReader(SlowProvider(), 0.05)) == ErrorCode.MODEL_UNAVAILABLE
    assert error_code(VisionReader(RaisingProvider(TimeoutError()), 5)) == ErrorCode.MODEL_UNAVAILABLE


def test_unexpected_provider_exception_is_not_swallowed() -> None:
    reader = VisionReader(RaisingProvider(RuntimeError("provider response body")), 5)
    with pytest.raises(RuntimeError):
        read(reader)


@pytest.mark.parametrize(
    ("image", "mime", "expected"),
    [
        (b"GIF89a....", "image/png", ErrorCode.UNSUPPORTED_MEDIA_TYPE),
        (PNG, "image/jpeg", ErrorCode.UNSUPPORTED_MEDIA_TYPE),
        (PNG, "image/gif", ErrorCode.UNSUPPORTED_MEDIA_TYPE),
        (b"", "image/png", ErrorCode.UNSUPPORTED_MEDIA_TYPE),
        (PNG + bytes(MAX_IMAGE_BYTES), "image/png", ErrorCode.FILE_TOO_LARGE),
    ],
)
def test_image_boundary_is_checked_before_provider_call(
    image: bytes,
    mime: str,
    expected: ErrorCode,
) -> None:
    provider = StaticProvider(json.dumps(VALID_OUTPUT))
    assert error_code(VisionReader(provider, 5), image, mime) == expected
    assert provider.calls == []


def test_default_settings_build_a_disabled_reader() -> None:
    assert error_code(build_vision_reader(Settings(_env_file=None))) == ErrorCode.MODEL_UNAVAILABLE
def test_http_pipeline_returns_envelopes_for_model_unavailable_and_unexpected_error(
    disabled_vision: Any,
) -> None:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.post("/read/unavailable")
    async def unavailable(request: Request) -> dict[str, Any]:
        extraction = await get_vision_reader().read(PNG, "image/png")
        return success_response(request, extraction.model_dump(mode="json")).model_dump()

    @app.post("/read/unexpected")
    async def unexpected(request: Request) -> dict[str, Any]:
        reader = VisionReader(RaisingProvider(RuntimeError("provider secret body")), 5)
        extraction = await reader.read(PNG, "image/png")
        return success_response(request, extraction.model_dump(mode="json")).model_dump()

    register_exception_handlers(app)
    client = TestClient(app, raise_server_exceptions=False)
    unavailable_response = client.post("/read/unavailable")
    unexpected_response = client.post("/read/unexpected")
    assert unavailable_response.status_code == 503
    assert unavailable_response.json()["error"]["code"] == "MODEL_UNAVAILABLE"
    assert unexpected_response.status_code == 500
    assert unexpected_response.json()["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "provider secret body" not in unexpected_response.text
    assert set(unexpected_response.json()) == {"success", "data", "error", "meta"}
