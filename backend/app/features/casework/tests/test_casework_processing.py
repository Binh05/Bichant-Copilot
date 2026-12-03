import logging
from datetime import timedelta
from typing import Any

import pytest

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.domain.states import ProcessingStatus
from app.features.casework.tests.fakes import build_world
from app.features.casework.tests.support import (
    ACCOUNT,
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    vision_output,
)
from app.platform.llm.schemas import VisionExtraction

RECEIPT_IMAGE = png_bytes(b"receipt")
STATEMENT_IMAGE = png_bytes(b"statement")
RECEIPT_ROW: Any = ("outgoing", 5_000_000, "2026-11-29T14:48:00+07:00", "FT0004")
STATEMENT_ROW: Any = ("outgoing", 5_000_000, "2026-11-29T14:49:00+07:00", None)


def case_with_images(world=None, **vision) -> CaseClient:
    client, current = build_client(world, **vision) if world is None else build_client(world)
    case = create_case(client, current)
    assert case.upload(png_bytes(b"1")).status_code == 201
    return case


def test_processing_runs_synchronously_and_returns_complete_result() -> None:
    case = case_with_images()
    response = case.process()
    data = assert_envelope(response)["data"]
    assert response.status_code == 200
    assert data["status"] == "needs_review"
    assert data["processed_evidence_count"] == 1
    assert data["pending_question_count"] == 0
    assert data["field_count"] >= 4
    assert data["failed_evidence_count"] == 0
    [call] = case.world.vision.calls
    evidence_id = str(next(iter(case.world.store.state.evidence)))
    assert call.case_id == case.case_id
    assert call.images == ((evidence_id, len(png_bytes(b"1")), "image/png"),)
    assert call.new_ids == {evidence_id}
    review = case.review()
    assert len(review["transactions"]) == 4
    assert all(item["is_confirmed"] is False for item in review["transactions"])
    assert {item["status"] for item in review["fields"]} == {"extracted"}
    assert review["required_field_keys"] == ["recipient.account_number", "victim.full_name", "victim.phone"]
    assert "storage_key" not in str(review)
    state = assert_envelope(case.call("GET"))["data"]
    assert state["status"] == "needs_review"
    assert state["progress"]["pending_field_count"] == data["field_count"]


def test_processing_requires_evidence_and_valid_state() -> None:
    client, world = build_client()
    case = create_case(client, world)
    empty = case.process()
    assert empty.status_code == 409
    assert error_code(empty) == "INVALID_CASE_STATE"
    missing_key = case.call("POST", "/processing")
    assert missing_key.status_code == 400


def test_provider_unavailable_commits_nothing_and_keeps_evidence_pending() -> None:
    world = build_world(None)
    case = case_with_images(world)
    response = case.process()
    assert response.status_code == 503
    assert error_code(response) == "MODEL_UNAVAILABLE"
    assert world.store.state.fields == {} and world.store.state.transactions == {}
    assert world.store.state.questions == {} and len(world.store.state.idempotency) == 1
    evidence = next(iter(world.store.state.evidence.values()))
    assert evidence.processing_status is ProcessingStatus.PENDING
    assert assert_envelope(case.call("GET"))["data"]["status"] == "created"
    world.vision.output = vision_output()
    assert case.process().status_code == 200


def test_invalid_provider_output_marks_evidence_failed_and_retry_recovers() -> None:
    world = build_world(AppException(ErrorCode.FIELD_VALUE_INVALID))
    case = case_with_images(world)
    response = case.process()
    assert response.status_code == 422
    assert error_code(response) == "FIELD_VALUE_INVALID"
    evidence = next(iter(world.store.state.evidence.values()))
    assert evidence.processing_status is ProcessingStatus.FAILED
    assert evidence.error_code == "FIELD_VALUE_INVALID"
    assert world.store.state.fields == {}
    retry_too_soon = case.call("POST", f"/evidence/{evidence.id}/retry")
    assert retry_too_soon.status_code == 422
    world.vision.output = vision_output()
    retried = case.call("POST", f"/evidence/{evidence.id}/retry")
    assert retried.status_code == 200
    assert assert_envelope(retried)["data"]["processing_status"] == "processed"
    assert len(world.store.state.transactions) == 4
    again = case.call("POST", f"/evidence/{evidence.id}/retry")
    assert again.status_code == 409
    assert error_code(again) == "INVALID_EVIDENCE_STATE"


def test_all_pending_images_are_read_in_one_call_and_a_failure_commits_nothing() -> None:
    world = build_world(None)
    client, _ = build_client(world)
    case = create_case(client, world)
    case.upload(png_bytes(b"first"))
    case.upload(png_bytes(b"second"))
    response = case.process()
    assert response.status_code == 503
    [call] = world.vision.calls
    assert len(call.images) == 2 and call.new_ids == {item for item, _, _ in call.images}
    assert world.store.state.fields == {} and world.store.state.transactions == {}
    assert {item.processing_status for item in world.store.state.evidence.values()} == {ProcessingStatus.PENDING}


def test_permanent_reader_failure_marks_every_image_of_the_batch_failed() -> None:
    world = build_world(AppException(ErrorCode.FIELD_VALUE_INVALID))
    client, _ = build_client(world)
    case = create_case(client, world)
    case.upload(png_bytes(b"first"), png_bytes(b"second"))
    response = case.process()
    assert response.status_code == 422 and error_code(response) == "FIELD_VALUE_INVALID"
    stored = list(world.store.state.evidence.values())
    assert {item.processing_status for item in stored} == {ProcessingStatus.FAILED}
    assert {item.error_code for item in stored} == {"FIELD_VALUE_INVALID"}


def test_unreadable_image_fails_alone_and_the_rest_of_the_batch_is_stored() -> None:
    broken = png_bytes(b"broken")
    world = build_world(vision_output())
    world.vision.unreadable.add(broken)
    client, _ = build_client(world)
    case = create_case(client, world)
    assert case.upload(png_bytes(b"good"), broken).status_code == 201
    data = assert_envelope(case.process())["data"]
    assert data["processed_evidence_count"] == 1
    assert data["failed_evidence_count"] == 1
    failed = [item for item in world.store.state.evidence.values() if item.processing_status is ProcessingStatus.FAILED]
    assert len(failed) == 1 and failed[0].error_code == "UNSUPPORTED_MEDIA_TYPE"
    assert len(world.store.state.transactions) == 4
    assert {item.evidence_id for item in world.store.state.transactions.values()} != {failed[0].id}


def test_later_run_sends_processed_images_as_context_but_reads_only_new_ones() -> None:
    world = build_world(vision_output())
    client, _ = build_client(world)
    case = create_case(client, world)
    assert case.upload(png_bytes(b"old")).status_code == 201
    assert case.process().status_code == 200
    old_id = str(next(iter(world.store.state.evidence)))
    world.clock.advance(timedelta(minutes=1))
    assert case.call("POST", "/evidence/text", json={"content": "Goi 0912345678"}).status_code == 201
    assert case.upload(png_bytes(b"new")).status_code == 201
    assert case.process("process-key-0002").status_code == 200
    first, second = world.vision.calls
    new_id = next(str(item.id) for item in world.store.state.evidence.values() if item.storage_key and str(item.id) != old_id)
    assert first.new_ids == {old_id}
    assert [image_id for image_id, _, _ in second.images] == [old_id, new_id]
    assert second.new_ids == {new_id}
    assert len(world.store.state.transactions) == 4


def test_claimed_receipt_becomes_a_review_note_and_never_a_transaction() -> None:
    chat = png_bytes(b"chat-with-bill")
    world = build_world(vision_output())
    world.vision.scripts[chat] = rows()
    world.vision.claimed_receipts[chat] = 12_000_000
    client, _ = build_client(world)
    case = create_case(client, world)
    assert case.upload(chat).status_code == 201
    assert case.process().status_code == 200
    evidence_id = str(next(iter(world.store.state.evidence)))
    review = case.review()
    assert review["transactions"] == []
    assert review["notes"] == [
        {
            "evidence_id": evidence_id,
            "kind": "claimed_receipt",
            "message": "Ảnh biên lai 12.000.000 đ trong tin nhắn có thể là bill giả, chưa tính vào thiệt hại.",
        }
    ]
    assert [item["evidence_id"] for item in review["source_images"]] == [evidence_id]
    assert case.upload(png_bytes(b"receipt")).status_code == 201
    assert case.process("process-key-0002").status_code == 200
    assert len(case.review()["notes"]) == 1


def test_storage_read_failure_is_transient_and_not_marked_failed() -> None:
    case = case_with_images()
    case.world.storage.objects.clear()
    response = case.process()
    assert response.status_code == 503
    assert error_code(response) == "STORAGE_UNAVAILABLE"
    evidence = next(iter(case.world.store.state.evidence.values()))
    assert evidence.processing_status is ProcessingStatus.PENDING


def test_processing_is_idempotent_and_does_not_call_provider_twice() -> None:
    case = case_with_images()
    first = assert_envelope(case.process("process-key-0001"))["data"]
    second = assert_envelope(case.process("process-key-0001"))["data"]
    assert second == first
    assert len(case.world.vision.calls) == 1
    third = assert_envelope(case.process("process-key-0002"))["data"]
    assert third["processed_evidence_count"] == 1
    assert len(case.world.vision.calls) == 1
    assert len(case.world.store.state.transactions) == 4


def test_processing_deduplicates_repeated_extractions() -> None:
    case = case_with_images()
    case.upload(png_bytes(b"2"))
    case.process()
    assert len(case.world.store.state.transactions) == 4
    names = [item.field_key for item in case.world.store.state.fields.values()]
    assert names.count("victim.full_name") == 1
    assert names.count("recipient.account_number") == 1


def scripted_case(outputs: dict[bytes, VisionExtraction]) -> CaseClient:
    world = build_world(vision_output())
    world.vision.scripts.update(outputs)
    client, _ = build_client(world)
    return create_case(client, world)


def rows(*items: Any) -> VisionExtraction:
    return vision_output(transactions=items, fields=False)


@pytest.mark.parametrize(
    ("second_row", "expected_count"),
    [
        (STATEMENT_ROW, 1),
        (("outgoing", 5_000_000, "2026-11-29T14:50:00+07:00", "FT0004"), 1),
        (("outgoing", 5_000_000, "2026-11-29T14:49:00+07:00", "FT0005"), 2),
        (("outgoing", 5_000_000, "2026-11-29T14:51:00+07:00", None), 2),
        (("incoming", 5_000_000, "2026-11-29T14:49:00+07:00", None), 2),
        (("outgoing", 5_000_001, "2026-11-29T14:49:00+07:00", None), 2),
    ],
)
def test_one_transfer_seen_on_two_images_in_one_run_is_stored_once(second_row: Any, expected_count: int) -> None:
    case = scripted_case({RECEIPT_IMAGE: rows(RECEIPT_ROW), STATEMENT_IMAGE: rows(second_row)})
    assert case.upload(RECEIPT_IMAGE, STATEMENT_IMAGE).status_code == 201
    assert case.process().status_code == 200
    assert len(case.world.vision.calls) == 1
    assert len(case.review()["transactions"]) == expected_count


def test_statement_line_matching_a_stored_receipt_is_not_added_by_a_later_run() -> None:
    case = scripted_case({RECEIPT_IMAGE: rows(RECEIPT_ROW), STATEMENT_IMAGE: rows(STATEMENT_ROW)})
    assert case.upload(RECEIPT_IMAGE).status_code == 201
    assert case.process().status_code == 200
    assert case.upload(STATEMENT_IMAGE).status_code == 201
    assert case.process("process-key-0002").status_code == 200
    transactions = case.review()["transactions"]
    assert len(transactions) == 1
    assert transactions[0]["transaction_code"] == "FT0004"
    assert {item.processing_status for item in case.world.store.state.evidence.values()} == {ProcessingStatus.PROCESSED}


def test_clearer_receipt_adds_the_missing_code_and_links_its_own_image() -> None:
    case = scripted_case({STATEMENT_IMAGE: rows(STATEMENT_ROW), RECEIPT_IMAGE: rows(RECEIPT_ROW)})
    assert case.upload(STATEMENT_IMAGE).status_code == 201
    assert case.process().status_code == 200
    initial, = case.review()["transactions"]
    assert initial["transaction_code"] is None
    assert case.upload(RECEIPT_IMAGE).status_code == 201
    assert case.process("process-key-0002").status_code == 200
    review = case.review()
    updated, = review["transactions"]
    assert updated["id"] == initial["id"] and updated["transaction_code"] == "FT0004"
    assert updated["transaction_code_evidence_id"] != initial["evidence_id"]
    assert updated["transaction_code_evidence_id"] in {image["evidence_id"] for image in review["source_images"]}
    assert not updated["is_confirmed"]


def test_recovered_code_on_confirmed_transaction_remains_a_suggestion_until_accepted() -> None:
    case = scripted_case({STATEMENT_IMAGE: rows(STATEMENT_ROW), RECEIPT_IMAGE: rows(RECEIPT_ROW)})
    assert case.upload(STATEMENT_IMAGE).status_code == 201
    assert case.process().status_code == 200
    assert case.confirm_transaction(case.review()["transactions"][0]).status_code == 200
    assert case.upload(RECEIPT_IMAGE).status_code == 201
    assert case.process("process-key-0002").status_code == 200
    transaction, = case.review()["transactions"]
    assert transaction["transaction_code"] is None and transaction["is_confirmed"]
    assert transaction["suggested_transaction_code"] == "FT0004"
    accepted = case.confirm_transaction(transaction, transaction_code=transaction["suggested_transaction_code"])
    updated = assert_envelope(accepted)["data"]["transaction"]
    assert updated["transaction_code"] == "FT0004" and updated["suggested_transaction_code"] is None
    assert updated["transaction_code_evidence_id"] == transaction["transaction_code_evidence_id"]


def test_saving_the_same_confirmed_code_preserves_its_evidence_source() -> None:
    case = scripted_case({RECEIPT_IMAGE: rows(RECEIPT_ROW)})
    assert case.upload(RECEIPT_IMAGE).status_code == 201
    assert case.process().status_code == 200
    transaction, = case.review()["transactions"]
    accepted = case.confirm_transaction(transaction)
    confirmed = assert_envelope(accepted)["data"]["transaction"]
    response = case.confirm_transaction(confirmed, transaction_code=confirmed["transaction_code"])
    saved = assert_envelope(response)["data"]["transaction"]
    assert saved["transaction_code_evidence_id"] == confirmed["transaction_code_evidence_id"]


def test_manual_transaction_without_an_image_requires_review_and_replays() -> None:
    client, world = build_client()
    case = create_case(client, world)
    body = {"direction": "outgoing", "amount_vnd": 200_000, "occurred_at": "2026-11-29T14:05:00+07:00"}
    response = case.call("POST", "/transactions", key="manual-key-0001", json=body)
    assert response.status_code == 201, response.text
    data = assert_envelope(response)["data"]
    assert data["transaction"]["evidence_id"] is None and not data["transaction"]["is_confirmed"]
    replay = case.call("POST", "/transactions", key="manual-key-0001", json=body)
    assert assert_envelope(replay)["data"] == data
    assert len(case.review()["transactions"]) == 1
    assert data["totals"]["loss_vnd"] == 0
    confirmed = case.confirm_transaction(data["transaction"])
    assert assert_envelope(confirmed)["data"]["totals"]["loss_vnd"] == 200_000


def test_two_lines_with_the_same_amount_on_one_image_stay_separate() -> None:
    first = ("outgoing", 500_000, "2026-11-29T14:30:00+07:00", None)
    second = ("outgoing", 500_000, "2026-11-29T14:31:00+07:00", None)
    case = scripted_case({STATEMENT_IMAGE: rows(first, second)})
    assert case.upload(STATEMENT_IMAGE).status_code == 201
    assert case.process().status_code == 200
    times = sorted(item["occurred_at"] for item in case.review()["transactions"])
    assert len(times) == 2 and times[0] != times[1]


def test_text_evidence_yields_structured_candidates_only() -> None:
    client, world = build_client()
    case = create_case(client, world)
    case.call("POST", "/evidence/text", json={"content": "Goi 0912345678 hoac vao https://scam.example/pay de nhan tien"})
    response = case.process()
    assert response.status_code == 200
    assert world.vision.calls == []
    review = case.review()
    values = {(item["field_key"], str(item["raw_value"])) for item in review["fields"]}
    assert ("contact.phone", "+84912345678") in values
    assert ("contact.url", "https://scam.example/pay") in values
    assert all("nhan tien" not in str(item["raw_value"]) for item in review["fields"])


def test_follow_up_questions_are_capped_and_resolve_state() -> None:
    client, world = build_client(fields=False, transactions=())
    case = create_case(client, world)
    case.upload(png_bytes(b"gaps"))
    data = assert_envelope(case.process())["data"]
    assert data["status"] == "needs_followup"
    assert data["pending_question_count"] == 3
    questions = assert_envelope(case.call("GET", "/follow-up-questions"))["data"]["items"]
    assert [item["sequence_no"] for item in questions] == [1, 2, 3]
    assert all(item["reason"] and item["status"] == "pending" for item in questions)
    blocked = case.call("POST", "/confirm")
    assert blocked.status_code == 409
    by_text = {item["question"]: item for item in questions}
    account_question = next(item for text, item in by_text.items() if "tài khoản" in text)
    bad = case.call("PUT", f"/follow-up-questions/{account_question['id']}/answer", json={"answer": {"value": "970412345678"}})
    assert bad.status_code == 422
    assert error_code(bad) == "FIELD_VALUE_INVALID"
    ok = case.call("PUT", f"/follow-up-questions/{account_question['id']}/answer", json={"answer": {"value": ACCOUNT}})
    assert assert_envelope(ok)["data"]["status"] == "answered"
    repeat = case.call("PUT", f"/follow-up-questions/{account_question['id']}/answer", json={"answer": {"value": ACCOUNT}})
    assert repeat.status_code == 200
    changed = case.call("PUT", f"/follow-up-questions/{account_question['id']}/answer", json={"answer": {"value": {**ACCOUNT, "bank_code": "TCB"}}})
    assert changed.status_code == 409
    assert error_code(changed) == "INVALID_CASE_STATE"
    others = [item for item in questions if item["id"] != account_question["id"]]
    for item in others:
        assert case.call("PUT", f"/follow-up-questions/{item['id']}/skip").status_code == 200
    assert case.call("PUT", f"/follow-up-questions/{others[0]['id']}/skip").status_code == 200
    assert case.call("PUT", f"/follow-up-questions/{others[0]['id']}/answer", json={"answer": {"value": "x"}}).status_code == 409
    assert assert_envelope(case.call("GET"))["data"]["status"] == "needs_review"
    assert len(case.world.store.state.questions) == 3
    case.upload(png_bytes(b"more"))
    case.process("process-key-0009")
    assert len(case.world.store.state.questions) == 3
    missing = case.call("PUT", "/follow-up-questions/00000000-0000-4000-8000-000000000000/skip")
    assert missing.status_code == 404
    assert error_code(missing) == "RESOURCE_NOT_FOUND"


def test_logs_never_contain_tokens_accounts_or_storage_keys(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    world = build_world(AppException(ErrorCode.FIELD_VALUE_INVALID))
    case = case_with_images(world)
    case.process()
    world.storage.fail_delete = True
    case.call("DELETE")
    text = caplog.text
    keys = list(world.storage.objects)
    assert case.token not in text
    assert ACCOUNT["account_number"] not in text
    assert all(key not in text for key in keys)
