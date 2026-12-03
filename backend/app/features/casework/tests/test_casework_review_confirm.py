from app.features.casework.domain.states import CaseStatus, EntityRole, EntityType
from app.features.casework.tests.fakes import fake_fingerprint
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


def processed_case(**vision) -> CaseClient:
    client, world = build_client(**vision)
    case = create_case(client, world)
    case.upload(png_bytes(b"review"))
    assert case.process().status_code == 200
    return case


def case_status(case: CaseClient) -> CaseStatus:
    return case.world.store.state.cases[next(iter(case.world.store.state.cases))][0].status


def test_field_confirmation_requires_current_etag_and_schema_valid_values() -> None:
    case = processed_case()
    phone = case.field("victim.phone")
    no_header = case.call("PATCH", f"/fields/{phone['id']}", json={"action": "confirm"})
    assert no_header.status_code == 400
    assert error_code(no_header) == "INVALID_REQUEST"
    stale = case.call("PATCH", f"/fields/{phone['id']}", json={"action": "confirm"}, headers={"If-Match": '"99"'})
    assert stale.status_code == 409
    assert error_code(stale) == "STALE_RESOURCE"
    invalid = case.confirm_field(phone, "not a phone", with_value=True)
    assert invalid.status_code == 422
    assert error_code(invalid) == "FIELD_VALUE_INVALID"
    assert invalid.json()["error"]["details"][0]["field"] == "confirmed_value"
    ok = case.confirm_field(phone)
    data = assert_envelope(ok)["data"]
    assert data["status"] == "confirmed" and data["confirmed_value"] == "+84912345678"
    assert ok.headers["ETag"] == f'"{data["version"]}"'
    replay = case.confirm_field(phone)
    assert replay.status_code == 409
    corrected = case.call(
        "PATCH",
        f"/fields/{phone['id']}",
        json={"action": "confirm", "confirmed_value": "0987 654 321"},
        headers={"If-Match": ok.headers["ETag"]},
    )
    assert assert_envelope(corrected)["data"]["confirmed_value"] == "+84987654321"


def test_field_validation_is_key_specific() -> None:
    case = processed_case()
    account = case.field("recipient.account_number")
    for value in ("970412345678", {"account_number": "970412345678"}, {"account_number": "1", "bank_code": "VCB"}, 5):
        response = case.confirm_field(account, value, with_value=True)
        assert response.status_code == 422, value
        assert error_code(response) == "FIELD_VALUE_INVALID"
    summary = case.field("incident.summary")
    assert case.confirm_field(summary, 12345, with_value=True).status_code == 422
    assert case.confirm_field(summary, "Da mat tien", with_value=True).status_code == 200
    rejected = case.call("PATCH", f"/fields/{case.field('victim.full_name')['id']}", json={"action": "reject", "confirmed_value": "x"})
    assert rejected.status_code == 422
    unknown = case.call("PATCH", f"/fields/{summary['id']}", json={"action": "delete"}, headers={"If-Match": '"1"'})
    assert unknown.status_code == 422


def test_rejecting_required_field_triggers_follow_up_question() -> None:
    case = processed_case()
    name = case.field("victim.full_name")
    response = case.call("PATCH", f"/fields/{name['id']}", json={"action": "reject"}, headers={"If-Match": f'"{name["version"]}"'})
    assert assert_envelope(response)["data"]["status"] == "rejected"
    assert case_status(case) is CaseStatus.NEEDS_FOLLOWUP
    questions = assert_envelope(case.call("GET", "/follow-up-questions"))["data"]["items"]
    assert len(questions) == 1 and "Họ và tên" in questions[0]["question"]
    answered = case.call(
        "PUT",
        f"/follow-up-questions/{questions[0]['id']}/answer",
        json={"answer": {"value": "Tran Van Hai"}},
    )
    assert answered.status_code == 200
    assert case_status(case) is CaseStatus.NEEDS_REVIEW
    assert case.field("victim.full_name")["confirmed_value"] == "Tran Van Hai"


def test_conflicting_values_block_confirmation_until_one_is_chosen() -> None:
    client, world = build_client()
    case = create_case(client, world)
    case.upload(png_bytes(b"a"))
    case.process()
    other = vision_output(transactions=())
    other_fields = other.model_copy(
        update={"fields": [item.model_copy(update={"value": "0987654321"}) if item.field_key == "victim.phone" else item for item in other.fields]}
    )
    world.vision.output = other_fields
    case.upload(png_bytes(b"b"))
    case.process("process-key-0002")
    review = case.review()
    assert [item["field_key"] for item in review["conflicts"]] == ["victim.phone"]
    blocked = case.call("POST", "/confirm")
    assert blocked.status_code == 422
    assert error_code(blocked) == "CASE_NOT_CONFIRMABLE"
    codes = {(item["field"], item["code"]) for item in blocked.json()["error"]["details"]}
    assert ("victim.phone", "FIELD_CONFLICT") in codes
    chosen = review["conflicts"][0]["field_ids"][0]
    field = next(item for item in review["fields"] if item["id"] == chosen)
    assert case.confirm_field(field).status_code == 200
    after = case.review()
    assert after["conflicts"] == []
    assert sorted(item["status"] for item in after["fields"] if item["field_key"] == "victim.phone") == ["confirmed", "rejected"]


def test_confirm_reports_every_missing_requirement() -> None:
    case = processed_case()
    response = case.call("POST", "/confirm")
    assert response.status_code == 422
    body = assert_envelope(response)
    assert body["error"]["code"] == "CASE_NOT_CONFIRMABLE"
    fields = {item["field"] for item in body["error"]["details"]}
    assert fields == {"recipient.account_number", "victim.full_name", "victim.phone"}
    assert case_status(case) is CaseStatus.NEEDS_REVIEW


def test_confirm_state_gate() -> None:
    client, world = build_client()
    case = create_case(client, world)
    created = case.call("POST", "/confirm")
    assert created.status_code == 409
    assert error_code(created) == "INVALID_CASE_STATE"


def test_confirm_computes_documented_vector_from_confirmed_data_only() -> None:
    case = processed_case()
    for key in ("victim.full_name", "victim.phone", "recipient.account_number"):
        assert case.confirm_field(case.field(key)).status_code == 200
    transactions = case.review()["transactions"]
    unconfirmed_timeline = assert_envelope(case.call("GET", "/timeline"))["data"]
    assert unconfirmed_timeline["totals"]["loss_vnd"] == 0
    for transaction in transactions:
        if transaction["amount_vnd"] != 5_000_000:
            assert case.confirm_transaction(transaction).status_code == 200
    partial = assert_envelope(case.call("GET", "/timeline"))["data"]["totals"]
    assert partial["total_outgoing_vnd"] == 1_700_000 and partial["loss_vnd"] == 1_440_000
    last = next(item for item in case.review()["transactions"] if item["amount_vnd"] == 5_000_000)
    assert case.confirm_transaction(last).status_code == 200
    confirmed = case.call("POST", "/confirm")
    data = assert_envelope(confirmed)["data"]
    assert data["totals"] == {
        "total_outgoing_vnd": 6_700_000,
        "total_incoming_vnd": 260_000,
        "loss_vnd": 6_440_000,
        "currency": "VND",
    }
    assert data["case"]["status"] == "ready"
    assert data["case"]["allowed_actions"][0] == "view_timeline"
    assert data["action_item_count"] >= 4
    timeline = assert_envelope(case.call("GET", "/timeline"))["data"]
    assert timeline["totals"]["loss_vnd"] == 6_440_000
    assert [item["amount_vnd"] for item in timeline["transactions"]] == [200_000, 260_000, 1_500_000, 5_000_000]
    assert all(item["counterparty_account_masked"] is None for item in timeline["transactions"])
    stored = next(iter(case.world.store.state.cases.values()))[0]
    assert stored.incident_summary is None and stored.incident_at is not None
    assert stored.urgent_score == 85
    assert data["case"]["urgent_score"] == 85


def test_entities_are_linked_only_from_confirmed_data() -> None:
    case = processed_case()
    for key in ("victim.full_name", "victim.phone"):
        case.confirm_field(case.field(key))
    unconfirmed_account = case.field("recipient.account_number")
    blocked = case.call("POST", "/confirm")
    assert blocked.status_code == 422
    assert case.world.store.state.entities == {} and case.world.store.state.links == []
    case.confirm_field(unconfirmed_account)
    transactions = case.review()["transactions"]
    first = transactions[0]
    patched = case.confirm_transaction(first, counterparty_account=ACCOUNT, bank_name="Vietcombank")
    assert patched.status_code == 200
    assert assert_envelope(patched)["data"]["transaction"]["counterparty_account_masked"] == "VCB •••• 5678"
    assert case.world.store.state.links == []
    unconfirmed_other = transactions[1]
    case.call(
        "PATCH",
        f"/transactions/{unconfirmed_other['id']}",
        json={"counterparty_account": {"account_number": "111122223333", "bank_code": "TCB"}},
        headers={"If-Match": f'"{unconfirmed_other["version"]}"'},
    )
    assert case.call("POST", "/confirm").status_code == 200
    state = case.world.store.state
    masked = {entity.masked_value for entity in state.entities.values()}
    assert masked == {"VCB •••• 5678", "TCB •••• 3333"}
    linked = {(state.entities[link.entity_id].masked_value, link.role, link.source_type.value) for link in state.links}
    assert ("VCB •••• 5678", EntityRole.RECIPIENT, "transaction") in linked
    assert not any(value == "TCB •••• 3333" for value, _, _ in linked)
    for entity in state.entities.values():
        assert entity.entity_type is EntityType.BANK_ACCOUNT
        assert entity.fingerprint in {fake_fingerprint("VCB:970412345678"), fake_fingerprint("TCB:111122223333")}
        assert "970412345678" not in entity.masked_value


def test_transaction_patch_validates_etag_and_recomputes_totals() -> None:
    case = processed_case()
    transaction = next(item for item in case.review()["transactions"] if item["amount_vnd"] == 1_500_000)
    for changes in ({"amount_vnd": -5}, {"amount_vnd": 1.5}, {"amount_vnd": "100"}, {"direction": "sideways"}, {"occurred_at": "2026-11-29T14:20:00"}, {"counterparty_account": {"account_number": "x"}}):
        response = case.confirm_transaction(transaction, **changes)
        assert response.status_code == 422, changes
        assert error_code(response) == "FIELD_VALUE_INVALID"
    stale = case.call("PATCH", f"/transactions/{transaction['id']}", json={"confirm": True}, headers={"If-Match": '"7"'})
    assert stale.status_code == 409
    missing_header = case.call("PATCH", f"/transactions/{transaction['id']}", json={"confirm": True})
    assert missing_header.status_code == 400
    forbidden = case.call("PATCH", f"/transactions/{transaction['id']}", json={"totals": 1}, headers={"If-Match": '"1"'})
    assert forbidden.status_code == 422
    ok = case.confirm_transaction(transaction, amount_vnd=2_000_000)
    data = assert_envelope(ok)["data"]
    assert data["totals"]["total_outgoing_vnd"] == 2_000_000 and data["totals"]["loss_vnd"] == 2_000_000
    assert ok.headers["ETag"] == f'"{data["transaction"]["version"]}"'
    unknown = case.call("PATCH", "/transactions/00000000-0000-4000-8000-000000000000", json={"confirm": True}, headers={"If-Match": '"1"'})
    assert unknown.status_code == 404
    assert error_code(unknown) == "RESOURCE_NOT_FOUND"


def test_editing_a_ready_case_reopens_it_and_marks_documents_stale() -> None:
    case = processed_case()
    for key in ("victim.full_name", "victim.phone", "recipient.account_number"):
        case.confirm_field(case.field(key))
    for transaction in case.review()["transactions"]:
        case.confirm_transaction(transaction, bank_name="Vietcombank")
    assert case.call("POST", "/confirm").status_code == 200
    created = case.call("POST", "/documents", key="documents-key-0001", json={"document_types": ["statement", "trace_request"]})
    assert created.status_code == 201
    assert [item["is_stale"] for item in assert_envelope(created)["data"]["items"]] == [False, False]
    edited = case.confirm_transaction(case.review()["transactions"][0], amount_vnd=250_000)
    assert edited.status_code == 200
    assert case_status(case) is CaseStatus.PROCESSING
    stale = assert_envelope(case.call("GET", "/documents"))["data"]["items"]
    assert [item["is_stale"] for item in stale] == [True, True]
    blocked = case.call("POST", "/documents", key="documents-key-0002", json={"document_types": ["statement"]})
    assert blocked.status_code == 409
    assert error_code(blocked) == "INVALID_CASE_STATE"
    assert assert_envelope(case.process("process-key-0007"))["data"]["status"] == "needs_review"
    assert case.call("POST", "/confirm").status_code == 200
    fresh = case.call("POST", "/documents", key="documents-key-0003", json={"document_types": ["statement"]})
    assert assert_envelope(fresh)["data"]["items"][0]["is_stale"] is False
    listing = assert_envelope(case.call("GET", "/documents"))["data"]["items"]
    assert sorted(item["is_stale"] for item in listing) == [False, True, True]


def test_action_items_can_only_be_completed_or_skipped() -> None:
    case = processed_case()
    for key in ("victim.full_name", "victim.phone", "recipient.account_number"):
        case.confirm_field(case.field(key))
    for transaction in case.review()["transactions"]:
        case.confirm_transaction(transaction)
    case.call("POST", "/confirm")
    items = assert_envelope(case.call("GET", "/action-items"))["data"]["items"]
    priorities = [item["priority"] for item in items]
    assert priorities == sorted(priorities, reverse=True)
    assert {"stop_transfers", "call_bank_hotline:VCB", "keep_evidence", "report_police"} <= {item["rule_code"] for item in items}
    assert all(item["sources"] for item in items)
    target = items[0]
    no_header = case.call("PATCH", f"/action-items/{target['id']}", json={"status": "done"})
    assert no_header.status_code == 400 and error_code(no_header) == "INVALID_REQUEST"
    done = case.call("PATCH", f"/action-items/{target['id']}", json={"status": "done"}, headers={"If-Match": f'"{target["version"]}"'})
    data = assert_envelope(done)["data"]
    assert data["status"] == "done" and data["completed_at"] is not None
    assert done.headers["ETag"] == f'"{data["version"]}"'
    skipped = case.call("PATCH", f"/action-items/{items[1]['id']}", json={"status": "skipped"}, headers={"If-Match": f'"{items[1]["version"]}"'})
    assert assert_envelope(skipped)["data"]["status"] == "skipped"
    stale = case.call("PATCH", f"/action-items/{items[2]['id']}", json={"status": "done"}, headers={"If-Match": '"9"'})
    assert stale.status_code == 409 and error_code(stale) == "STALE_RESOURCE"
    for payload in ({"status": "pending"}, {"status": "done", "title": "x"}, {"priority": 1}, {}):
        response = case.call("PATCH", f"/action-items/{items[2]['id']}", json=payload, headers={"If-Match": f'"{items[2]["version"]}"'})
        assert response.status_code == 422, payload
    missing = case.call("PATCH", "/action-items/00000000-0000-4000-8000-000000000000", json={"status": "done"})
    assert missing.status_code == 404
    unchanged = {item["rule_code"] for item in assert_envelope(case.call("GET", "/action-items"))["data"]["items"]}
    assert unchanged == {item["rule_code"] for item in items}
