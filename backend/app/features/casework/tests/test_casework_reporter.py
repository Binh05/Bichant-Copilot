from typing import Any

import pytest

from app.features.casework.domain.states import FieldStatus
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    request_documents,
)

REPORTER = {
    "full_name": " Nguyễn Thị Lan ",
    "phone": "0912 345 678",
    "address": "12 Lê Lợi, phường Bến Nghé, TP. Hồ Chí Minh",
    "date_of_birth": "1990-01-31",
    "id_number": "001190012345",
    "id_issued_on": "2021-06-01",
    "id_issued_by": "Cục Cảnh sát QLHC về TTXH",
}


def case_without_reporter() -> CaseClient:
    client, world = build_client(fields=False)
    case = create_case(client, world)
    assert case.upload(png_bytes(b"reporter")).status_code == 201
    assert case.process().status_code == 200
    return case


def save(case: CaseClient, body: dict[str, Any]) -> Any:
    return case.call("PUT", "/reporter", json=body)


def reporter_fields(case: CaseClient) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    for item in case.world.store.state.fields.values():
        if item.field_key.startswith("victim.") and item.status is FieldStatus.CONFIRMED:
            found.setdefault(item.field_key, []).append(item.confirmed_value)
    return found


def confirm_all_transactions(case: CaseClient) -> None:
    for transaction in case.review()["transactions"]:
        assert case.confirm_transaction(transaction).status_code == 200


def test_reporter_form_stores_normalized_confirmed_fields() -> None:
    case = case_without_reporter()
    response = save(case, REPORTER)
    data = assert_envelope(response)["data"]
    assert response.status_code == 200
    assert data == {**REPORTER, "full_name": "Nguyễn Thị Lan", "phone": "+84912345678"}
    assert reporter_fields(case) == {
        "victim.full_name": ["Nguyễn Thị Lan"],
        "victim.phone": ["+84912345678"],
        "victim.address": [REPORTER["address"]],
        "victim.date_of_birth": ["1990-01-31"],
        "victim.id_number": ["001190012345"],
        "victim.id_issued_on": ["2021-06-01"],
        "victim.id_issued_by": ["Cục Cảnh sát QLHC về TTXH"],
    }
    assert assert_envelope(case.call("GET", "/follow-up-questions"))["data"]["items"] == []


def test_confirm_requires_reporter_name_and_phone_without_using_question_slots() -> None:
    case = case_without_reporter()
    confirm_all_transactions(case)
    blocked = case.call("POST", "/confirm")
    assert blocked.status_code == 422 and error_code(blocked) == "CASE_NOT_CONFIRMABLE"
    details = {(item["field"], item["code"]) for item in blocked.json()["error"]["details"]}
    assert details == {("reporter.full_name", "FIELD_REQUIRED"), ("reporter.phone", "FIELD_REQUIRED")}
    assert case.world.store.state.questions == {}
    assert save(case, {"full_name": "Nguyen Thi Lan", "phone": "0912345678"}).status_code == 200
    confirmed = case.call("POST", "/confirm")
    assert confirmed.status_code == 200, confirmed.text


@pytest.mark.parametrize(
    ("changes", "field", "code"),
    [
        ({"phone": "12345"}, "phone", "PHONE_INVALID"),
        ({"full_name": "   "}, "full_name", "TEXT_LENGTH_INVALID"),
        ({"date_of_birth": "31/01/1990"}, "date_of_birth", "DATE_INVALID"),
        ({"date_of_birth": "2099-01-01", "id_issued_on": None}, "date_of_birth", "DATE_IN_FUTURE"),
        ({"id_issued_on": "1980-01-01"}, "id_issued_on", "DATE_BEFORE_BIRTH"),
        ({"id_number": "12345"}, "id_number", "ID_NUMBER_INVALID"),
        ({"id_issued_by": "x" * 151}, "id_issued_by", "TEXT_LENGTH_INVALID"),
        ({"address": "x" * 501}, "address", "TEXT_LENGTH_INVALID"),
    ],
)
def test_invalid_reporter_values_are_rejected_and_nothing_is_stored(changes: dict[str, Any], field: str, code: str) -> None:
    case = case_without_reporter()
    response = save(case, {**REPORTER, **changes})
    assert response.status_code == 422 and error_code(response) == "FIELD_VALUE_INVALID"
    assert {(item["field"], item["code"]) for item in response.json()["error"]["details"]} == {(field, code)}
    assert reporter_fields(case) == {}


@pytest.mark.parametrize(
    "body",
    [
        {"phone": "0912345678"},
        {"full_name": "Nguyen Thi Lan"},
        {"full_name": "Nguyen Thi Lan", "phone": "0912345678", "email": "a@b.vn"},
        {"full_name": 5, "phone": "0912345678"},
    ],
)
def test_malformed_reporter_body_goes_through_the_validation_envelope(body: dict[str, Any]) -> None:
    case = case_without_reporter()
    response = save(case, body)
    assert response.status_code == 422 and error_code(response) == "VALIDATION_ERROR"
    assert reporter_fields(case) == {}


def test_saving_again_replaces_values_without_duplicates() -> None:
    case = case_without_reporter()
    assert save(case, REPORTER).status_code == 200
    before = len(case.world.store.state.fields)
    assert save(case, REPORTER).status_code == 200
    assert len(case.world.store.state.fields) == before
    assert save(case, {"full_name": "Tran Van Hai", "phone": "0987654321"}).status_code == 200
    assert reporter_fields(case) == {"victim.full_name": ["Tran Van Hai"], "victim.phone": ["+84987654321"]}
    assert case.review()["conflicts"] == []


def test_reporter_needs_a_live_case_token() -> None:
    case = case_without_reporter()
    other = create_case(case.client, case.world, key="create-key-0002")
    response = other.client.put(case.path("/reporter"), headers=other.headers, json=REPORTER)
    assert response.status_code == 404 and error_code(response) == "CASE_NOT_FOUND"
    anonymous = case.client.put(case.path("/reporter"), json=REPORTER)
    assert anonymous.status_code == 401
    assert reporter_fields(case) == {}


def test_extra_reporter_details_reach_the_police_report_and_bad_ones_are_dropped() -> None:
    case = case_without_reporter()
    assert save(case, {**REPORTER, "address": "x" * 300}).status_code == 200
    confirm_all_transactions(case)
    assert case.call("POST", "/confirm").status_code == 200
    response = request_documents(case, ["statement"])
    assert response.status_code == 201, response.text
    [document] = case.world.pdf.rendered
    text = "\n".join(line for section in document.sections for line in section.lines)
    assert "Ngày sinh: 31/01/1990" in text
    assert "Số CCCD/CMND: 001190012345, cấp ngày 01/06/2021, nơi cấp Cục Cảnh sát QLHC về TTXH" in text
    assert "x" * 300 not in text
