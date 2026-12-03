import logging
from datetime import timedelta

import pytest

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.domain.states import ProcessingStatus
from app.features.casework.tests.fakes import World, build_world
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    vision_output,
)

SMS = "VCB: TK 0011xxx -2,000,000 VND luc 29-11-2026 14:30. Goi 0912345678 de duoc hoan tien"
SMS_ROW = ("outgoing", 2_000_000, "2026-11-29T14:30:00+07:00", "FT26333123456")


def text_case(world: World) -> CaseClient:
    client, _ = build_client(world)
    return create_case(client, world)


def paste(case: CaseClient, content: str) -> str:
    response = case.call("POST", "/evidence/text", json={"content": content})
    assert response.status_code == 201, response.text
    return str(assert_envelope(response)["data"]["id"])


def test_sms_balance_notification_becomes_a_transaction_and_keeps_regex_contacts() -> None:
    world = build_world(vision_output())
    world.vision.text_scripts[SMS] = vision_output(transactions=(SMS_ROW,), fields=False)
    case = text_case(world)
    text_id = paste(case, SMS)
    data = assert_envelope(case.process())["data"]
    assert data["processed_evidence_count"] == 1 and data["failed_evidence_count"] == 0
    [call] = world.vision.calls
    assert call.images == () and call.texts == ((text_id, SMS),) and call.new_ids == {text_id}
    review = case.review()
    [transaction] = review["transactions"]
    assert transaction["evidence_id"] == text_id and transaction["amount_vnd"] == 2_000_000
    assert transaction["transaction_code"] == "FT26333123456" and not transaction["is_confirmed"]
    values = {(item["field_key"], str(item["raw_value"])) for item in review["fields"]}
    assert ("contact.phone", "+84912345678") in values


def test_text_and_images_share_one_reader_call() -> None:
    world = build_world(vision_output())
    world.vision.text_scripts[SMS] = vision_output(transactions=(SMS_ROW,), fields=False)
    case = text_case(world)
    text_id = paste(case, SMS)
    assert case.upload(png_bytes(b"receipt")).status_code == 201
    assert case.process().status_code == 200
    [call] = world.vision.calls
    assert len(call.images) == 1 and call.texts == ((text_id, SMS),)
    assert len(call.new_ids) == 2
    assert len(case.review()["transactions"]) == 5


def test_only_five_texts_are_sent_and_the_rest_are_read_by_rules() -> None:
    world = build_world(vision_output())
    case = text_case(world)
    ids = []
    for index in range(6):
        ids.append(paste(case, f"Tin {index}: goi 09123456{index:02d}"))
        world.clock.advance(timedelta(seconds=1))
    assert case.process().status_code == 200
    [call] = world.vision.calls
    assert [item for item, _ in call.texts] == ids[:5]
    statuses = {item.processing_status for item in world.store.state.evidence.values()}
    assert statuses == {ProcessingStatus.PROCESSED}
    phones = {item["raw_value"] for item in case.review()["fields"] if item["field_key"] == "contact.phone"}
    assert "+84912345605" in phones and len(phones) == 6


def test_text_only_processing_falls_back_to_rules_when_the_model_fails(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    world = build_world(None)
    case = text_case(world)
    paste(case, SMS)
    data = assert_envelope(case.process())["data"]
    assert data["processed_evidence_count"] == 1 and data["status"] == "needs_review"
    assert case.review()["transactions"] == []
    assert any(item["field_key"] == "contact.phone" for item in case.review()["fields"])
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert "Pasted text was read by rules only because the model did not answer" in warnings
    assert "0912345678" not in caplog.text


def test_failed_mixed_batch_keeps_the_text_pending() -> None:
    world = build_world(AppException(ErrorCode.MODEL_UNAVAILABLE))
    case = text_case(world)
    paste(case, SMS)
    assert case.upload(png_bytes(b"receipt")).status_code == 201
    response = case.process()
    assert response.status_code == 503 and error_code(response) == "MODEL_UNAVAILABLE"
    statuses = {item.processing_status for item in world.store.state.evidence.values()}
    assert statuses == {ProcessingStatus.PENDING}
    assert world.store.state.fields == {}


def test_text_the_model_did_not_mention_is_still_processed() -> None:
    world = build_world(vision_output())
    case = text_case(world)
    paste(case, "Chao ban")
    data = assert_envelope(case.process())["data"]
    assert data["processed_evidence_count"] == 1 and data["failed_evidence_count"] == 0
