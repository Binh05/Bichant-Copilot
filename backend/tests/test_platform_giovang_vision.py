import asyncio
import io
import logging
import threading
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from giovang_agent.llm import (
    Budget,
    ConverseRequest,
    ConverseResponse,
    FakeClient,
    LLMAccessDenied,
    LLMClient,
    LLMUnavailable,
    text_reply,
    tool_reply,
)
from giovang_agent.reader.prompt import READER_TOOL_NAME
from giovang_agent.schemas import VN_TZ
from PIL import Image

from app.core.exceptions import AppException, ErrorCode
from app.platform.llm.client import VisionProviderError, VisionReader
from app.platform.llm.giovang import GioVangVisionProvider
from app.platform.llm.runner import THREAD_NAME_PREFIX
from app.platform.llm.schemas import (
    MAX_CASE_TEXTS,
    VisionCaseReading,
    VisionImage,
    VisionText,
)

CASE_ID = "case-lan"
RECEIPT = "ev-receipt"
STATEMENT = "ev-statement"
CHAT = "ev-chat"
OLD = "ev-old"
NEW = "ev-new"
BROKEN = "ev-broken"
NOW = datetime(2026, 11, 29, 15, 0, tzinfo=VN_TZ)
ACCOUNT = "0123456789"
BAIT_ACCOUNT = "0345678912"
PHONE = "0987654321"
TRANSFER_CODE = "FT26333123456"
COUNTERPARTY = "NGUYEN VAN B"
EMPTY = {"fields": [], "transactions": []}
BROKEN_PNG = b"\x89PNG\r\n\x1a\n" + bytes(64)


def image_bytes(color: str, image_format: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (48, 32), color).save(buffer, format=image_format)
    return buffer.getvalue()


def png(evidence_id: str, color: str = "white") -> VisionImage:
    return VisionImage(evidence_id=evidence_id, data=image_bytes(color, "PNG"), mime_type="image/png")


def jpeg(evidence_id: str, color: str = "white") -> VisionImage:
    return VisionImage(evidence_id=evidence_id, data=image_bytes(color, "JPEG"), mime_type="image/jpeg")


def field(value: Any, confidence: str = "high") -> dict[str, Any]:
    return {"value": value, "confidence": confidence}


def movement(appears_in: Sequence[str], **values: Any) -> dict[str, Any]:
    return {"appears_in": list(appears_in), **values}


def contact(kind: str, value: str, image_id: str, confidence: str = "high") -> dict[str, Any]:
    return {"kind": kind, "value": field(value, confidence), "image_id": image_id}


def reader_reply(reading: dict[str, Any]) -> FakeClient:
    return FakeClient(tool_reply(READER_TOOL_NAME, reading))


def usage(tmp_path: Path, **limits: Any) -> Budget:
    settings: dict[str, Any] = {"daily_usd": 1.0, "max_calls_per_case": 40, "log_path": tmp_path / "u.jsonl"}
    settings.update(limits)
    return Budget(**settings)


def reader_for(
    budget: Budget,
    client_factory: Callable[[], LLMClient] | None = None,
    timeout_seconds: float = 5,
) -> VisionReader:
    options: dict[str, Any] = {"budget_factory": lambda: budget, "clock": lambda: NOW}
    if client_factory is not None:
        options["client_factory"] = client_factory
    return VisionReader(GioVangVisionProvider(**options), timeout_seconds)


def read(reader: VisionReader, images: Sequence[VisionImage], new_ids: Sequence[str] | None = None) -> VisionCaseReading:
    targets = frozenset(image.evidence_id for image in images) if new_ids is None else frozenset(new_ids)
    return asyncio.run(reader.read_case(CASE_ID, images, targets))


def failure(reader: VisionReader, images: Sequence[VisionImage]) -> AppException:
    with pytest.raises(AppException) as captured:
        read(reader, images)
    return captured.value


def image_blocks(fake: FakeClient) -> int:
    return sum("image" in block for block in fake.last_request.to_api()["messages"][0]["content"])


LAN_READING: dict[str, Any] = {
    "images": [
        {"image_id": RECEIPT, "doc_type": "transfer_receipt", "readable": True},
        {"image_id": STATEMENT, "doc_type": "statement", "readable": True},
        {"image_id": CHAT, "doc_type": "chat", "readable": True},
    ],
    "transactions": [
        movement(
            [RECEIPT, STATEMENT],
            direction=field("out"),
            amount_vnd=field(5_000_000),
            occurred_at=field("2026-11-29T14:48:00+07:00"),
            transaction_ref=field(TRANSFER_CODE),
            own_bank=field("VCB"),
            counterparty_account=field(ACCOUNT),
            counterparty_bank=field("TCB"),
            counterparty_name=field(COUNTERPARTY),
            role=field("scam_transfer"),
        ),
        movement(
            [STATEMENT],
            direction=field("in"),
            amount_vnd=field(260_000, "medium"),
            occurred_at=field("2026-11-29T14:20:00+07:00"),
            own_bank=field("VCB"),
            counterparty_account=field(BAIT_ACCOUNT),
            counterparty_bank=field("OTHER"),
            role=field("bait_received"),
        ),
        movement(
            [STATEMENT],
            direction=field("in"),
            amount_vnd=field(15_000_000),
            occurred_at=field("2026-11-25T09:00:00+07:00"),
            own_bank=field("VCB"),
            role=field("unrelated"),
        ),
    ],
    "contacts": [
        contact("phone", PHONE, CHAT),
        contact("link", "zalo.me/lua-dao", CHAT, "medium"),
        contact("handle", "@lua_dao", CHAT),
    ],
}

LAN_EXPECTED: dict[str, Any] = {
    "items": {
        RECEIPT: {
            "fields": [],
            "transactions": [
                {
                    "direction": "outgoing",
                    "amount_vnd": 5_000_000,
                    "occurred_at": "2026-11-29T14:48:00+07:00",
                    "transaction_code": TRANSFER_CODE,
                    "bank_name": "VCB",
                    "counterparty_name": COUNTERPARTY,
                    "counterparty_account": {"account_number": ACCOUNT, "bank_code": "TCB"},
                    "confidence": 0.9,
                }
            ],
        },
        STATEMENT: {
            "fields": [],
            "transactions": [
                {
                    "direction": "incoming",
                    "amount_vnd": 260_000,
                    "occurred_at": "2026-11-29T14:20:00+07:00",
                    "transaction_code": None,
                    "bank_name": "VCB",
                    "counterparty_name": None,
                    "counterparty_account": {"account_number": BAIT_ACCOUNT, "bank_code": None},
                    "confidence": 0.6,
                }
            ],
        },
        CHAT: {
            "fields": [
                {"field_key": "contact.phone", "value": PHONE, "confidence": 0.9},
                {"field_key": "contact.url", "value": "https://zalo.me/lua-dao", "confidence": 0.6},
            ],
            "transactions": [],
        },
    },
    "notes": [],
    "unreadable": [],
    "incomplete": [],
}


def lan_images() -> list[VisionImage]:
    return [png(RECEIPT), jpeg(STATEMENT, "red"), png(CHAT, "blue")]


def test_lan_case_batch_keeps_scam_rows_on_their_first_image_and_contacts_as_fields(tmp_path: Path) -> None:
    threads: list[str] = []

    def answer(request: ConverseRequest) -> ConverseResponse:
        threads.append(threading.current_thread().name)
        return tool_reply(READER_TOOL_NAME, LAN_READING)

    fake = FakeClient(answer)
    budget = usage(tmp_path)
    result = read(reader_for(budget, lambda: fake), lan_images())
    assert result.model_dump(mode="json") == LAN_EXPECTED
    assert fake.calls == 1
    assert image_blocks(fake) == 3
    assert budget.calls_for_case(CASE_ID) == 1
    assert threads and threads[0].startswith(THREAD_NAME_PREFIX)
    prompt = [block["text"] for block in fake.last_request.to_api()["messages"][0]["content"] if "text" in block]
    assert "15:00 ngày 29/11/2026" in prompt[-1]


def test_every_read_builds_a_fresh_client_and_uses_the_reader_model_setting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GIOVANG_READER_MODEL", "claude-sonnet-4.6")
    monkeypatch.setenv("GIOVANG_MODEL_ID_CLAUDE_SONNET_4_6", "test-sonnet")
    built: list[FakeClient] = []

    def client_factory() -> LLMClient:
        built.append(reader_reply({"transactions": []}))
        return built[-1]

    reader = reader_for(usage(tmp_path), client_factory)
    result = read(reader, [png(RECEIPT)])
    assert result.items[RECEIPT].model_dump() == EMPTY
    assert result.unreadable == [] and result.incomplete == [RECEIPT]
    read(reader, [png(RECEIPT)])
    assert [client.calls for client in built] == [1, 1]
    assert built[0].last_request.model_id == "test-sonnet"


def test_receipts_shown_only_as_a_claim_become_notes_for_new_and_old_images(tmp_path: Path) -> None:
    fake = reader_reply(
        {
            "transactions": [
                movement(
                    [CHAT],
                    direction=field("in"),
                    amount_vnd=field(12_000_000),
                    role=field("bait_received"),
                    shown_only_as_claim=True,
                ),
                movement(
                    [OLD],
                    direction=field("in"),
                    shown_only_as_claim=True,
                    doubts=[{"field": "amount_vnd", "reason": "cut_off"}],
                ),
            ]
        }
    )
    result = read(reader_for(usage(tmp_path), lambda: fake), [png(OLD), png(CHAT, "blue")], [CHAT])
    assert result.model_dump(mode="json") == {
        "items": {CHAT: EMPTY},
        "notes": [
            {"evidence_id": CHAT, "kind": "claimed_receipt", "amount_vnd": 12_000_000},
            {"evidence_id": OLD, "kind": "claimed_receipt", "amount_vnd": None},
        ],
        "unreadable": [],
        "incomplete": [],
    }


def test_duplicate_unrelated_and_incomplete_rows_never_become_transactions(tmp_path: Path) -> None:
    fake = reader_reply(
        {
            "transactions": [
                movement([RECEIPT], direction=field("out"), amount_vnd=field(5_000_000), role=field("scam_transfer")),
                movement([RECEIPT], direction=field("out"), amount_vnd=field(5_000_000), role=field("duplicate")),
                movement([RECEIPT], direction=field("in"), amount_vnd=field(15_000_000), role=field("unrelated")),
                movement([RECEIPT], amount_vnd=field(700_000), role=field("scam_transfer")),
                movement(
                    [RECEIPT],
                    direction=field("out"),
                    role=field("scam_transfer"),
                    doubts=[{"field": "amount_vnd", "reason": "blurry"}],
                ),
                movement([RECEIPT], direction=field("out"), amount_vnd=field(1_500_000), role=field("unclear")),
                movement([RECEIPT], direction=field("out"), amount_vnd=field(200_000)),
            ]
        }
    )
    result = read(reader_for(usage(tmp_path), lambda: fake), [png(RECEIPT)])
    rows = result.items[RECEIPT].transactions
    assert [(row.direction, row.amount_vnd) for row in rows] == [
        ("outgoing", 5_000_000),
        ("outgoing", 1_500_000),
        ("outgoing", 200_000),
    ]
    assert result.notes == []


def test_png_signature_with_a_broken_body_is_reported_unreadable(tmp_path: Path) -> None:
    broken = VisionImage(evidence_id=BROKEN, data=BROKEN_PNG, mime_type="image/png")
    fake = reader_reply(
        {"transactions": [movement([RECEIPT], direction=field("out"), amount_vnd=field(200_000), role=field("scam_transfer"))]}
    )
    result = read(reader_for(usage(tmp_path), lambda: fake), [broken, png(RECEIPT)])
    assert result.unreadable == [BROKEN]
    assert result.items[BROKEN].model_dump() == EMPTY
    assert result.items[RECEIPT].transactions[0].amount_vnd == 200_000
    assert image_blocks(fake) == 1


def test_batch_of_only_broken_images_is_unreadable_without_a_model_call(tmp_path: Path) -> None:
    second = "ev-broken-2"
    images = [
        VisionImage(evidence_id=BROKEN, data=BROKEN_PNG, mime_type="image/png"),
        VisionImage(evidence_id=second, data=b"\xff\xd8\xff\xe0" + bytes(32), mime_type="image/jpeg"),
    ]
    fake = FakeClient()
    result = read(reader_for(usage(tmp_path), lambda: fake), images)
    assert result.unreadable == [BROKEN, second]
    assert fake.calls == 0


def test_rows_only_on_old_images_are_dropped_and_shared_rows_belong_to_the_new_image(tmp_path: Path) -> None:
    other_phone = "0911222333"
    fake = reader_reply(
        {
            "transactions": [
                movement([OLD], direction=field("out"), amount_vnd=field(5_000_000), role=field("scam_transfer")),
                movement([OLD, NEW], direction=field("out"), amount_vnd=field(200_000), role=field("scam_transfer")),
            ],
            "contacts": [contact("phone", PHONE, OLD), contact("phone", other_phone, NEW)],
        }
    )
    result = read(reader_for(usage(tmp_path), lambda: fake), [png(OLD), png(NEW, "green")], [NEW])
    assert list(result.items) == [NEW]
    assert [row.amount_vnd for row in result.items[NEW].transactions] == [200_000]
    assert [item.value for item in result.items[NEW].fields] == [other_phone]
    assert image_blocks(fake) == 2


def test_missing_openai_key_is_model_unavailable(tmp_path: Path) -> None:
    budget = usage(tmp_path)
    error = failure(reader_for(budget), [png(RECEIPT)])
    assert (error.code, error.status_code) == (ErrorCode.MODEL_UNAVAILABLE, 503)
    assert '"outcome":"config"' in budget.log_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("limits", [{"daily_usd": 0}, {"max_calls_per_case": 0}])
def test_exhausted_budget_is_model_unavailable_without_a_model_call(tmp_path: Path, limits: dict[str, Any]) -> None:
    fake = FakeClient()
    error = failure(reader_for(usage(tmp_path, **limits), lambda: fake), [png(RECEIPT)])
    assert error.code == ErrorCode.MODEL_UNAVAILABLE
    assert fake.calls == 0


def test_model_slower_than_the_reader_timeout_is_model_unavailable(tmp_path: Path) -> None:
    release = threading.Event()

    def stall(request: ConverseRequest) -> ConverseResponse:
        release.wait(5)
        return tool_reply(READER_TOOL_NAME, {"transactions": []})

    try:
        error = failure(reader_for(usage(tmp_path), lambda: FakeClient(stall), timeout_seconds=0.05), [png(RECEIPT)])
    finally:
        release.set()
    assert error.code == ErrorCode.MODEL_UNAVAILABLE


@pytest.mark.parametrize(
    "script",
    [
        (LLMAccessDenied("401 rejected key sk-live-123"),),
        (LLMUnavailable("upstream 500"), LLMUnavailable("upstream 500")),
        (text_reply("I cannot call tools"), text_reply("still no tool")),
    ],
)
def test_model_errors_are_model_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    script: tuple[Any, ...],
) -> None:
    monkeypatch.setattr("giovang_agent.llm.structured._sleep", lambda seconds: None)
    error = failure(reader_for(usage(tmp_path), lambda: FakeClient(*script)), [png(RECEIPT)])
    assert error.code == ErrorCode.MODEL_UNAVAILABLE
    assert "sk-live-123" not in f"{error.message} {error.__cause__!r}"


def test_library_value_errors_become_provider_errors(tmp_path: Path) -> None:
    fake = FakeClient()
    budget = usage(tmp_path)
    provider = GioVangVisionProvider(client_factory=lambda: fake, budget_factory=lambda: budget, clock=lambda: NOW)
    images = [png(f"ev-{index}") for index in range(11)]
    with pytest.raises(VisionProviderError) as captured:
        asyncio.run(provider.extract_case(CASE_ID, images, frozenset({"ev-0"})))
    assert str(captured.value) == "ValueError"
    assert captured.value.__cause__ is None
    assert fake.calls == 0


def test_logs_never_contain_accounts_phones_or_model_text(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    budget = usage(tmp_path)
    read(reader_for(budget, lambda: reader_reply(LAN_READING)), lan_images())
    leaking = LLMAccessDenied(f"model echoed {ACCOUNT} {PHONE} {COUNTERPARTY} {TRANSFER_CODE}")
    error = failure(reader_for(budget, lambda: FakeClient(leaking)), lan_images())
    assert error.code == ErrorCode.MODEL_UNAVAILABLE
    warnings = [record for record in caplog.records if record.getMessage() == "Vision reader call failed"]
    assert [getattr(record, "error_type", None) for record in warnings] == ["LLMAccessDenied"]
    rendered = " ".join(record.getMessage() + repr(vars(record)) for record in caplog.records)
    exposed = f"{rendered} {error.message} {error.__cause__!r}"
    for secret in (ACCOUNT, BAIT_ACCOUNT, PHONE, COUNTERPARTY, TRANSFER_CODE, "zalo.me"):
        assert secret not in exposed

SMS = "ev-sms"
SMS_TEXT = (
    "VCB: TK 0011xxx -2,000,000 VND luc 29-11-2026 14:30. SD 1,200,000. "
    f"ND: chuyen tien {TRANSFER_CODE}"
)


def test_pasted_text_is_read_in_the_same_call_and_becomes_a_transaction(tmp_path: Path) -> None:
    fake = reader_reply(
        {
            "images": [{"image_id": SMS, "doc_type": "transfer_receipt", "readable": True}],
            "transactions": [
                movement(
                    [SMS],
                    direction=field("out"),
                    amount_vnd=field(2_000_000),
                    occurred_at=field("2026-11-29T14:30:00+07:00"),
                    transaction_ref=field(TRANSFER_CODE),
                    own_bank=field("VCB"),
                    role=field("scam_transfer"),
                )
            ],
        }
    )
    reader = reader_for(usage(tmp_path), lambda: fake)
    result = asyncio.run(
        reader.read_case(CASE_ID, [png(OLD)], frozenset({SMS}), [VisionText(evidence_id=SMS, text=SMS_TEXT)])
    )
    [row] = result.items[SMS].transactions
    assert (row.direction, row.amount_vnd, row.transaction_code) == ("outgoing", 2_000_000, TRANSFER_CODE)
    assert result.incomplete == [] and OLD not in result.items
    content = fake.last_request.to_api()["messages"][0]["content"]
    assert image_blocks(fake) == 1
    assert any(SMS_TEXT in block.get("text", "") for block in content)


def test_text_ids_are_validated_and_the_text_limit_is_enforced(tmp_path: Path) -> None:
    reader = reader_for(usage(tmp_path), lambda: FakeClient())
    too_many = [VisionText(evidence_id=f"ev-t{index}", text="x") for index in range(MAX_CASE_TEXTS + 1)]
    with pytest.raises(AppException) as captured:
        asyncio.run(reader.read_case(CASE_ID, [], frozenset({"ev-t0"}), too_many))
    assert captured.value.code == ErrorCode.INVALID_REQUEST
    with pytest.raises(AppException) as duplicated:
        asyncio.run(reader.read_case(CASE_ID, [png(SMS)], frozenset({SMS}), [VisionText(evidence_id=SMS, text="x")]))
    assert duplicated.value.code == ErrorCode.INVALID_REQUEST
