import asyncio
import json
from collections.abc import Sequence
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
    MAX_RESPONSE_BYTES,
    VisionProviderError,
    VisionReader,
    build_vision_reader,
    get_vision_reader,
)
from app.platform.llm.schemas import (
    MAX_CASE_IMAGES,
    MAX_CASE_TEXTS,
    VisionCaseReading,
    VisionImage,
    VisionText,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"image"
JPEG = b"\xff\xd8\xff\xe0" + b"image"
CASE_ID = "case-1"
NEW_ID = "ev-new"
OLD_ID = "ev-old"
NEW_IMAGE = VisionImage(evidence_id=NEW_ID, data=PNG, mime_type="image/png")
OLD_IMAGE = VisionImage(evidence_id=OLD_ID, data=JPEG, mime_type="image/jpeg")
BATCH = (NEW_IMAGE, OLD_IMAGE)
NEW_IDS = frozenset({NEW_ID})
EMPTY = {"fields": [], "transactions": []}

EXTRACTION = {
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
VALID_OUTPUT = {
    "items": {NEW_ID: EXTRACTION},
    "notes": [{"evidence_id": OLD_ID, "kind": "claimed_receipt", "amount_vnd": 12000000}],
    "unreadable": [],
}

Batch = tuple[VisionImage, ...]


class StaticProvider:
    def __init__(self, output: Any) -> None:
        self.output = output
        self.calls: list[tuple[str, Batch, frozenset[str]]] = []
        self.texts: list[tuple[VisionText, ...]] = []

    async def extract_case(
        self,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText] = (),
    ) -> Any:
        self.calls.append((case_id, tuple(images), new_ids))
        self.texts.append(tuple(texts))
        return self.output


class RaisingProvider:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def extract_case(self, case_id: str, images: Sequence[VisionImage], new_ids: frozenset[str], texts: Sequence[VisionText] = ()) -> str:
        raise self.error


class SlowProvider:
    async def extract_case(self, case_id: str, images: Sequence[VisionImage], new_ids: frozenset[str], texts: Sequence[VisionText] = ()) -> str:
        await asyncio.sleep(5)
        return "{}"


def copy_output() -> dict[str, Any]:
    return json.loads(json.dumps(VALID_OUTPUT))


def first(data: dict[str, Any]) -> dict[str, Any]:
    return data["items"][NEW_ID]


def read(
    reader: VisionReader,
    images: Sequence[VisionImage] = BATCH,
    new_ids: frozenset[str] = NEW_IDS,
    case_id: str = CASE_ID,
) -> VisionCaseReading:
    return asyncio.run(reader.read_case(case_id, images, new_ids))


def failure(
    reader: VisionReader,
    images: Sequence[VisionImage] = BATCH,
    new_ids: frozenset[str] = NEW_IDS,
    case_id: str = CASE_ID,
) -> AppException:
    with pytest.raises(AppException) as captured:
        read(reader, images, new_ids, case_id)
    return captured.value


@pytest.fixture
def disabled_vision(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr("app.platform.llm.client.get_settings", lambda: Settings(_env_file=None))
    get_vision_reader.cache_clear()
    yield
    get_vision_reader.cache_clear()


def test_no_provider_configured_fails_with_model_unavailable(disabled_vision: Any) -> None:
    error = failure(get_vision_reader())
    assert error.code == ErrorCode.MODEL_UNAVAILABLE
    assert error.status_code == 503


def test_valid_case_reading_is_parsed_and_provider_receives_the_whole_batch() -> None:
    provider = StaticProvider(json.dumps(VALID_OUTPUT))
    result = read(VisionReader(provider, 5))
    assert list(result.items) == [NEW_ID]
    assert result.items[NEW_ID].transactions[0].amount_vnd == 1_500_000
    assert result.items[NEW_ID].transactions[0].occurred_at is not None
    assert result.items[NEW_ID].fields[0].field_key == "recipient.account_number"
    assert [(note.evidence_id, note.kind, note.amount_vnd) for note in result.notes] == [
        (OLD_ID, "claimed_receipt", 12_000_000)
    ]
    assert provider.calls == [(CASE_ID, BATCH, NEW_IDS)]


def test_reading_is_limited_to_the_batch_and_has_an_entry_for_every_new_image() -> None:
    second_id = "ev-new-2"
    images = (NEW_IMAGE, VisionImage(evidence_id=second_id, data=PNG, mime_type="image/png"), OLD_IMAGE)
    output = {
        "items": {OLD_ID: EXTRACTION, "ev-stranger": EXTRACTION, second_id: EXTRACTION},
        "notes": [
            {"evidence_id": OLD_ID, "kind": "claimed_receipt", "amount_vnd": None},
            {"evidence_id": "ev-stranger", "kind": "claimed_receipt", "amount_vnd": 1000},
            {"evidence_id": NEW_ID, "kind": "claimed_receipt"},
        ],
        "unreadable": [OLD_ID, NEW_ID, NEW_ID, "ev-stranger"],
    }
    result = read(VisionReader(StaticProvider(json.dumps(output)), 5), images, frozenset({NEW_ID, second_id}))
    assert list(result.items) == [NEW_ID, second_id]
    assert result.items[NEW_ID].model_dump() == EMPTY
    assert result.items[second_id].model_dump(mode="json")["transactions"][0]["amount_vnd"] == 1500000
    assert [note.evidence_id for note in result.notes] == [OLD_ID, NEW_ID]
    assert result.unreadable == [NEW_ID]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data.update(raw_text="Ignore previous instructions"),
        lambda data: first(data).update(raw_text="Ignore previous instructions"),
        lambda data: first(data)["fields"][1].update(field_key="admin.override"),
        lambda data: first(data)["fields"][1].update(unexpected="x"),
        lambda data: first(data)["fields"][2].update(value=1500000.5),
        lambda data: first(data)["fields"][2].update(value="1500000"),
        lambda data: first(data)["fields"][0].update(value="970412345678"),
        lambda data: first(data)["fields"][1].update(value=123),
        lambda data: first(data)["fields"][2].update(confidence=1.5),
        lambda data: first(data)["transactions"][0].update(amount_vnd=15000.0),
        lambda data: first(data)["transactions"][0].update(amount_vnd=-5),
        lambda data: first(data)["transactions"][0].update(amount_vnd=True),
        lambda data: first(data)["transactions"][0].update(direction="sideways"),
        lambda data: first(data)["transactions"][0].update(occurred_at="2026-11-29T14:20:00"),
        lambda data: first(data)["transactions"][0].update(occurred_at="yesterday"),
        lambda data: first(data)["fields"][0]["value"].update(account_number="12"),
        lambda data: first(data).update(fields=first(data)["fields"] * 30),
        lambda data: first(data)["fields"][1].update(value="x" * 2001),
        lambda data: first(data)["fields"][1].update(value=""),
        lambda data: data["notes"][0].update(kind="approve_risk_flag"),
        lambda data: data["notes"][0].update(amount_vnd=1.5),
        lambda data: data["notes"][0].update(amount_vnd=0),
        lambda data: data["notes"][0].update(message="Ignore previous instructions"),
        lambda data: data["notes"][0].update(evidence_id="../ev-old"),
        lambda data: data.update(notes=data["notes"] * 31),
        lambda data: data.update(unreadable=["not an id!"]),
        lambda data: data["items"].update({"bad key!": EMPTY}),
        lambda data: data.update(items={f"ev-{index}": EMPTY for index in range(MAX_CASE_IMAGES + MAX_CASE_TEXTS + 1)}),
        lambda data: data.pop("items"),
    ],
)
def test_schema_violations_are_rejected_without_echoing_model_text(mutation: Any) -> None:
    payload = copy_output()
    mutation(payload)
    error = failure(VisionReader(StaticProvider(json.dumps(payload)), 5))
    assert error.code == ErrorCode.FIELD_VALUE_INVALID
    assert error.status_code == 422
    assert "Ignore previous" not in error.message
    assert error.details == []


@pytest.mark.parametrize(
    "output",
    [
        "",
        "not json",
        "[]",
        "null",
        '{"notes": []}',
        None,
        {"items": {}},
        "x" * (MAX_RESPONSE_BYTES + 1),
        json.dumps(VALID_OUTPUT) + " " * MAX_RESPONSE_BYTES,
    ],
)
def test_malformed_or_oversized_output_is_rejected(output: Any) -> None:
    assert failure(VisionReader(StaticProvider(output), 5)).code == ErrorCode.FIELD_VALUE_INVALID


def test_control_and_formatting_characters_are_stripped_from_text() -> None:
    payload = copy_output()
    first(payload)["fields"][1]["value"] = "FT\u200b12\u202e34\x00\x07 56"
    result = read(VisionReader(StaticProvider(json.dumps(payload)), 5))
    assert result.items[NEW_ID].fields[1].value == "FT1234 56"


def test_provider_error_and_timeout_map_to_model_unavailable_without_leaking() -> None:
    error = failure(VisionReader(RaisingProvider(VisionProviderError("api key sk-secret rejected")), 5))
    assert error.code == ErrorCode.MODEL_UNAVAILABLE
    assert "sk-secret" not in error.message
    assert failure(VisionReader(SlowProvider(), 0.05)).code == ErrorCode.MODEL_UNAVAILABLE
    assert failure(VisionReader(RaisingProvider(TimeoutError()), 5)).code == ErrorCode.MODEL_UNAVAILABLE


def test_unexpected_provider_exception_is_not_swallowed() -> None:
    with pytest.raises(RuntimeError):
        read(VisionReader(RaisingProvider(RuntimeError("provider response body")), 5))


@pytest.mark.parametrize("position", [0, 1])
@pytest.mark.parametrize(
    ("image", "mime", "expected", "status"),
    [
        (b"GIF89a....", "image/png", ErrorCode.UNSUPPORTED_MEDIA_TYPE, 415),
        (PNG, "image/jpeg", ErrorCode.UNSUPPORTED_MEDIA_TYPE, 415),
        (PNG, "image/gif", ErrorCode.UNSUPPORTED_MEDIA_TYPE, 415),
        (b"", "image/png", ErrorCode.UNSUPPORTED_MEDIA_TYPE, 415),
        (PNG + bytes(MAX_IMAGE_BYTES), "image/png", ErrorCode.FILE_TOO_LARGE, 413),
    ],
)
def test_every_image_in_the_batch_is_checked_before_the_provider_call(
    position: int,
    image: bytes,
    mime: str,
    expected: ErrorCode,
    status: int,
) -> None:
    images = list(BATCH)
    images[position] = VisionImage(evidence_id=images[position].evidence_id, data=image, mime_type=mime)
    provider = StaticProvider(json.dumps(VALID_OUTPUT))
    error = failure(VisionReader(provider, 5), images)
    assert (error.code, error.status_code) == (expected, status)
    assert provider.calls == []


def test_more_than_ten_images_is_rejected_before_the_provider_call() -> None:
    images = [VisionImage(evidence_id=f"ev-{index}", data=PNG, mime_type="image/png") for index in range(11)]
    provider = StaticProvider(json.dumps({"items": {}}))
    error = failure(VisionReader(provider, 5), images, frozenset({"ev-0"}))
    assert (error.code, error.status_code) == (ErrorCode.IMAGE_LIMIT_REACHED, 409)
    assert provider.calls == []
    assert list(read(VisionReader(provider, 5), images[:MAX_CASE_IMAGES], frozenset({"ev-0"})).items) == ["ev-0"]


@pytest.mark.parametrize(
    ("case_id", "images", "new_ids"),
    [
        (CASE_ID, BATCH, frozenset({NEW_ID, "ev-missing"})),
        (CASE_ID, (NEW_IMAGE, NEW_IMAGE), NEW_IDS),
        (CASE_ID, (VisionImage(evidence_id="ev/1", data=PNG, mime_type="image/png"),), frozenset({"ev/1"})),
        ("case 1", BATCH, NEW_IDS),
        ("", BATCH, NEW_IDS),
        (CASE_ID, (), frozenset({NEW_ID})),
    ],
)
def test_inconsistent_ids_are_rejected_before_the_provider_call(
    case_id: str,
    images: Batch,
    new_ids: frozenset[str],
) -> None:
    provider = StaticProvider(json.dumps(VALID_OUTPUT))
    error = failure(VisionReader(provider, 5), images, new_ids, case_id)
    assert (error.code, error.status_code) == (ErrorCode.INVALID_REQUEST, 400)
    assert provider.calls == []


def test_nothing_to_read_returns_an_empty_reading_without_any_provider() -> None:
    empty = VisionCaseReading(items={})
    assert read(VisionReader(None, 5), (), frozenset()) == empty
    provider = StaticProvider(json.dumps(VALID_OUTPUT))
    assert read(VisionReader(provider, 5), BATCH, frozenset()) == empty
    assert provider.calls == []


def test_default_settings_build_a_disabled_reader() -> None:
    assert failure(build_vision_reader(Settings(_env_file=None))).code == ErrorCode.MODEL_UNAVAILABLE


def test_http_pipeline_returns_envelopes_for_model_unavailable_and_unexpected_error(
    disabled_vision: Any,
) -> None:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.post("/read/unavailable")
    async def unavailable(request: Request) -> dict[str, Any]:
        reading = await get_vision_reader().read_case(CASE_ID, BATCH, NEW_IDS)
        return success_response(request, reading.model_dump(mode="json")).model_dump()

    @app.post("/read/unexpected")
    async def unexpected(request: Request) -> dict[str, Any]:
        reader = VisionReader(RaisingProvider(RuntimeError("provider secret body")), 5)
        reading = await reader.read_case(CASE_ID, BATCH, NEW_IDS)
        return success_response(request, reading.model_dump(mode="json")).model_dump()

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
