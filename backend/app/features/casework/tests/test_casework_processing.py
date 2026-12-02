import logging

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
    assert case.world.vision.calls == [(len(png_bytes(b"1")), "image/png")]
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


def test_provider_failure_rolls_back_earlier_evidence_in_same_request() -> None:
    world = build_world(vision_output())
    client, _ = build_client(world)
    case = create_case(client, world)
    case.upload(png_bytes(b"first"))
    case.upload(png_bytes(b"second"))
    calls = {"count": 0}
    original = world.vision.read

    async def flaky(image: bytes, mime_type: str):
        calls["count"] += 1
        if calls["count"] == 2:
            raise AppException(ErrorCode.MODEL_UNAVAILABLE)
        return await original(image, mime_type)

    world.vision.read = flaky
    response = case.process()
    assert response.status_code == 503
    assert world.store.state.fields == {} and world.store.state.transactions == {}
    assert {item.processing_status for item in world.store.state.evidence.values()} == {ProcessingStatus.PENDING}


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
