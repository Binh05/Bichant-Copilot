import asyncio
import logging
import re
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from acceptance_support import (
    ACCOUNT_NUMBER,
    APPEAL_ONLY_TOKEN,
    BANK_CODE,
    OTHER_ACCOUNT_NUMBER,
    REASON_CODES,
    RISK_ONLY_TOKEN,
    STAFF_READ_ONLY_TOKEN,
    Platform,
    Victim,
    assert_envelope,
    data_of,
    error_code,
    png_bytes,
    vision_payload,
)

from app import worker

API = "/api/v1"
PUBLIC_CHECK_KEYS = {
    "match",
    "risk_level",
    "decision",
    "reason_codes",
    "message",
    "appeal_reference",
    "checked_at",
    "disclaimer",
}
PUBLIC_REASONS = {
    "MULTIPLE_REPORTS",
    "SHARED_RECIPIENT_ACCOUNT",
    "RECENT_REPORTS",
    "REPEATED_TRANSFER_PATTERN",
    "APPROVED_RISK_FLAG",
}
APPEAL_TEXT = "Tôi là chủ tài khoản và đề nghị xem xét lại cảnh báo này."
PII_MARKERS = ("Nguyen Thi Lan", "NGUYEN VAN B", "0912345678", "0912 345 678", ACCOUNT_NUMBER, "Vietcombank")


def decision_of(stack: Platform, account: str = ACCOUNT_NUMBER, bank: str = BANK_CODE) -> str:
    return str(data_of(stack.check_account(account, bank))["decision"])


def pending_case(stack: Platform, *, account: str = ACCOUNT_NUMBER) -> Victim:
    victim = stack.create_case()
    image = png_bytes(f"pending-{stack.counter}".encode())
    stack.vision.script(image, vision_payload(account_number=account))
    assert victim.upload(image).status_code == 201
    assert victim.process().status_code == 200
    return victim


def submit_appeal(stack: Platform, reference: str, key: str = "appeal-key-0001") -> Any:
    return stack.client.post(
        f"{API}/appeals",
        json={"appeal_reference": reference, "contact_email": "Owner@Example.com", "statement": APPEAL_TEXT},
        headers={"Idempotency-Key": key},
    )


def warned_stack(stack: Platform) -> tuple[Victim, Victim, dict[str, Any], dict[str, Any]]:
    first, second, flag = stack.two_reporter_flag()
    approved = stack.approve_flag(flag)
    return first, second, flag, approved


def test_console_queue_lists_only_confirmed_cases_masked_with_code_computed_loss(stack: Platform) -> None:
    ready = stack.ready_case()
    unconfirmed = pending_case(stack)
    queue = data_of(stack.staff("GET", "/console/cases"))
    assert [item["case_id"] for item in queue["items"]] == [ready.case_id]
    item = queue["items"][0]
    assert item["loss_vnd"] == 6_440_000
    assert isinstance(item["loss_vnd"], int)
    assert 0 <= item["urgent_score"] <= 100
    assert item["masked_entities"] == ["VCB •••• 5678"]
    assert item["pending_risk_review"] is False
    hidden = stack.staff("GET", f"/console/cases/{unconfirmed.case_id}")
    assert hidden.status_code == 404
    assert error_code(hidden) in {"RESOURCE_NOT_FOUND", "CASE_NOT_FOUND"}


def test_console_responses_never_contain_victim_pii_tokens_or_raw_evidence(stack: Platform) -> None:
    first, second, flag = stack.two_reporter_flag()
    component = stack.component_of(first)
    responses = [
        stack.staff("GET", "/console/cases"),
        stack.staff("GET", f"/console/cases/{first.case_id}"),
        stack.staff("GET", f"/console/cases/{first.case_id}/component"),
        stack.staff("POST", f"/console/cases/{first.case_id}/component/brief", json={"component_version": component["component_version"]}),
        stack.staff("GET", "/console/risk-flags"),
    ]
    forbidden = [*PII_MARKERS, first.token, second.token, "Bi yeu cau nop phi", "storage", "fingerprint", flag["flag_id"] + "x"]
    keys = list(stack.storage_objects())
    for response in responses:
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        for value in (*forbidden, *keys):
            assert value not in response.text, value
        assert not re.search(r"\b09\d{8}\b", response.text)


def test_queue_filters_orders_and_paginates_without_gaps(stack: Platform) -> None:
    ready = [stack.ready_case(account_number=f"97041111000{index}") for index in range(3)]
    full = data_of(stack.staff("GET", "/console/cases?limit=100"))["items"]
    assert {item["case_id"] for item in full} == {victim.case_id for victim in ready}
    seen: list[str] = []
    cursor = None
    for _ in range(5):
        suffix = f"&cursor={cursor}" if cursor else ""
        page = data_of(stack.staff("GET", f"/console/cases?limit=1{suffix}"))
        seen.extend(item["case_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == [item["case_id"] for item in full]
    assert len(set(seen)) == 3
    assert data_of(stack.staff("GET", "/console/cases?status=closed"))["items"] == []
    assert data_of(stack.staff("GET", "/console/cases?min_urgent_score=100"))["items"] == []
    assert stack.staff("GET", "/console/cases?cursor=tampered-cursor-value").status_code in {400, 422}


def test_cases_sharing_a_confirmed_recipient_are_connected_and_distinct_accounts_are_not(stack: Platform) -> None:
    first = stack.ready_case()
    second = stack.ready_case()
    other = stack.ready_case(account_number=OTHER_ACCOUNT_NUMBER)
    shared = stack.component_of(first)
    assert {item["case_id"] for item in shared["cases"]} == {first.case_id, second.case_id}
    assert shared["case_count"] == 2
    assert shared["entity_count"] == 1
    assert shared["entities"][0]["supporting_case_count"] == 2
    assert shared["entities"][0]["roles"] == ["recipient"]
    assert shared["entities"][0]["masked_value"] == "VCB •••• 5678"
    assert {edge["case_id"] for edge in shared["edges"]} == {first.case_id, second.case_id}
    assert stack.component_of(second)["component_version"] == shared["component_version"]
    isolated = stack.component_of(other)
    assert [item["case_id"] for item in isolated["cases"]] == [other.case_id]
    assert isolated["case_count"] == 1
    assert isolated["entities"][0]["supporting_case_count"] == 1
    assert isolated["component_version"] != shared["component_version"]
    assert all(item["loss_vnd"] == 6_440_000 for item in shared["cases"])


def test_unconfirmed_cases_never_join_the_graph_or_inflate_support(stack: Platform) -> None:
    confirmed = stack.ready_case()
    pending_case(stack)
    component = stack.component_of(confirmed)
    assert component["case_count"] == 1
    assert component["entities"][0]["supporting_case_count"] == 1
    flag_attempt = stack.staff(
        "POST",
        "/console/risk-flags",
        headers={"Idempotency-Key": "flag-single-001"},
        json={
            "entity_id": stack.recipient_entity_id(confirmed),
            "risk_level": "high",
            "reason_codes": ["MULTIPLE_REPORTS"],
            "expires_at": None,
            "component_version": component["component_version"],
        },
    )
    assert 400 <= flag_attempt.status_code < 500
    assert_envelope(flag_attempt)
    assert stack.registry_store.state.flags == {}


def test_brief_numbers_come_from_confirmed_data_in_code_and_text_adds_none(stack: Platform) -> None:
    first = stack.ready_case()
    stack.ready_case()
    stack.ready_case(account_number=OTHER_ACCOUNT_NUMBER)
    component = stack.component_of(first)
    path = f"/console/cases/{first.case_id}/component/brief"
    brief = data_of(stack.staff("POST", path, json={"component_version": component["component_version"]}))
    assert brief["facts"] == {"case_count": 2, "total_confirmed_loss_vnd": 12_880_000, "common_entity_count": 1}
    assert brief["requires_staff_review"] is True
    allowed = {"2", "1", "12880000"}
    for text in (brief["summary"], brief["coordination_draft"]):
        numbers = {re.sub(r"[.,]", "", token) for token in re.findall(r"\d[\d.,]*\d|\d", text)}
        assert numbers <= allowed, numbers
    for marker in (*PII_MARKERS, "phạm tội", "lừa đảo chắc chắn"):
        assert marker not in brief["summary"] + brief["coordination_draft"]
    assert data_of(stack.staff("POST", path, json={"component_version": component["component_version"]})) == brief
    assert stack.registry_store.state.flags == {}


def test_brief_for_a_changed_component_is_stale_and_unknown_versions_never_trusted(stack: Platform) -> None:
    first = stack.ready_case()
    second = stack.ready_case()
    old = stack.component_of(first)["component_version"]
    third = stack.ready_case()
    path = f"/console/cases/{first.case_id}/component/brief"
    stale = stack.staff("POST", path, json={"component_version": old})
    assert stale.status_code == 409
    assert error_code(stale) == "STALE_COMPONENT"
    bogus = stack.staff("POST", path, json={"component_version": "sha256:" + "0" * 64})
    assert bogus.status_code == 409
    fresh = stack.component_of(first)
    assert fresh["case_count"] == 3
    brief = data_of(stack.staff("POST", path, json={"component_version": fresh["component_version"]}))
    assert brief["facts"]["total_confirmed_loss_vnd"] == 3 * 6_440_000
    assert second.case_id in {item["case_id"] for item in fresh["cases"]}
    assert third.case_id in {item["case_id"] for item in fresh["cases"]}
    assert stack.staff("POST", path, json={}).status_code == 422
    assert stack.staff("GET", f"/console/cases/{uuid4()}/component").status_code == 404


def test_account_check_lifecycle_pending_rejected_revoked_never_warn_and_approved_does(stack: Platform) -> None:
    first, second, flag = stack.two_reporter_flag()
    timeline = [("no flag", decision_of(stack, OTHER_ACCOUNT_NUMBER))]
    timeline.append(("pending", decision_of(stack)))
    approved = stack.approve_flag(flag)
    timeline.append(("approved", decision_of(stack)))
    revoked = data_of(stack.decide_flag(approved, "revoke"))
    timeline.append(("revoked", decision_of(stack)))
    assert revoked["status"] == "revoked"
    assert timeline == [("no flag", "no_match"), ("pending", "no_match"), ("approved", "warn"), ("revoked", "no_match")]
    assert first.case_id != second.case_id


def test_rejected_flag_never_warns_and_cannot_be_approved_later(stack: Platform) -> None:
    _, _, flag = stack.two_reporter_flag()
    rejected = data_of(stack.decide_flag(flag, "reject"))
    assert rejected["status"] == "rejected"
    assert decision_of(stack) == "no_match"
    again = stack.decide_flag(rejected, "approve")
    assert again.status_code == 409
    assert decision_of(stack) == "no_match"


def test_no_match_payload_has_no_safe_verdict_and_no_appeal_reference(stack: Platform) -> None:
    data = data_of(stack.check_account())
    assert set(data) == PUBLIC_CHECK_KEYS
    assert data["match"] is False
    assert data["risk_level"] == "unknown"
    assert data["decision"] == "no_match"
    assert data["reason_codes"] == []
    assert data["appeal_reference"] is None
    assert "safe" not in data["risk_level"] and "safe" not in data["decision"]
    assert "không đồng nghĩa tài khoản an toàn" in data["disclaimer"]


def test_approved_warning_matches_only_the_exact_normalized_account(stack: Platform) -> None:
    warned_stack(stack)
    assert decision_of(stack) == "warn"
    assert decision_of(stack, "9704 1234 5678") == "warn"
    assert decision_of(stack, "9704-1234-5678") == "warn"
    assert decision_of(stack, ACCOUNT_NUMBER, BANK_CODE.lower()) == "warn"
    assert decision_of(stack, ACCOUNT_NUMBER, "TCB") == "no_match"
    assert decision_of(stack, "970412345679") == "no_match"
    assert decision_of(stack, OTHER_ACCOUNT_NUMBER) == "no_match"
    assert decision_of(stack, "12345678") == "no_match"


def test_public_warning_exposes_no_case_victim_flag_or_staff_data(stack: Platform) -> None:
    first, second, flag, approved = warned_stack(stack)
    response = stack.check_account()
    data = data_of(response)
    assert set(data) == PUBLIC_CHECK_KEYS
    assert data["match"] is True
    assert data["decision"] == "warn"
    assert data["risk_level"] == "high"
    assert set(data["reason_codes"]) <= PUBLIC_REASONS
    assert data["appeal_reference"].startswith("gv_appeal_ref_")
    assert "không phải kết luận chủ tài khoản phạm tội" in data["disclaimer"]
    for hidden in (
        first.case_id,
        second.case_id,
        first.token,
        flag["flag_id"],
        flag["entity_id"],
        approved["approved_by"],
        "staff-demo",
        "supporting",
        "6440000",
        "6.440.000",
        "reviewer",
        *PII_MARKERS,
    ):
        assert hidden not in response.text, hidden
    for hidden_in_reference in (first.case_id, second.case_id, ACCOUNT_NUMBER, "staff-demo"):
        assert hidden_in_reference not in data["appeal_reference"]
    assert response.headers["Cache-Control"] == "no-store"


def test_flag_creation_computes_support_in_code_and_enforces_reviewer_rules(stack: Platform) -> None:
    first = stack.ready_case()
    stack.ready_case()
    component = stack.component_of(first)
    body = {
        "entity_id": stack.recipient_entity_id(first),
        "risk_level": "high",
        "reason_codes": REASON_CODES,
        "expires_at": None,
        "component_version": component["component_version"],
    }
    headers = {"Idempotency-Key": "flag-rules-0001"}
    for extra in ({"supporting_case_count": 99}, {"status": "approved"}, {"approved_by": "me"}, {"case_id": first.case_id}):
        rejected = stack.staff("POST", "/console/risk-flags", headers=headers, json={**body, **extra})
        assert rejected.status_code == 422
        assert error_code(rejected) == "VALIDATION_ERROR"
    assert stack.staff("POST", "/console/risk-flags", token=STAFF_READ_ONLY_TOKEN, headers=headers, json=body).status_code == 403
    assert stack.staff("POST", "/console/risk-flags", token=APPEAL_ONLY_TOKEN, headers=headers, json=body).status_code == 403
    created = stack.staff("POST", "/console/risk-flags", headers=headers, json=body)
    flag = data_of(created, 201)
    assert flag["status"] == "pending"
    assert flag["supporting_case_count"] == 2
    assert flag["approved_by"] is None
    assert created.headers["ETag"] == flag["etag"]
    replay = data_of(stack.staff("POST", "/console/risk-flags", headers=headers, json=body), 201)
    assert replay["flag_id"] == flag["flag_id"]
    conflict = stack.staff("POST", "/console/risk-flags", headers={"Idempotency-Key": "flag-rules-0002"}, json=body)
    assert conflict.status_code == 409
    assert error_code(conflict) == "ACTIVE_RISK_FLAG_EXISTS"
    reused = stack.staff("POST", "/console/risk-flags", headers=headers, json={**body, "risk_level": "low"})
    assert reused.status_code == 409
    assert error_code(reused) == "IDEMPOTENCY_KEY_REUSED"
    assert len(stack.registry_store.state.flags) == 1
    assert data_of(stack.staff("GET", "/console/cases"))["items"][0]["pending_risk_review"] is True


def test_flag_for_unknown_entity_or_stale_component_is_rejected(stack: Platform) -> None:
    first = stack.ready_case()
    stack.ready_case()
    component = stack.component_of(first)
    base = {
        "entity_id": stack.recipient_entity_id(first),
        "risk_level": "high",
        "reason_codes": REASON_CODES,
        "expires_at": None,
        "component_version": component["component_version"],
    }
    unknown = stack.staff("POST", "/console/risk-flags", headers={"Idempotency-Key": "flag-unknown-01"}, json={**base, "entity_id": str(uuid4())})
    assert unknown.status_code == 404
    stale = stack.staff("POST", "/console/risk-flags", headers={"Idempotency-Key": "flag-stale-0001"}, json={**base, "component_version": "sha256:" + "1" * 64})
    assert stale.status_code == 409
    assert error_code(stale) == "STALE_COMPONENT"
    bad_reason = stack.staff("POST", "/console/risk-flags", headers={"Idempotency-Key": "flag-reason-001"}, json={**base, "reason_codes": ["VICTIM_NAME_IS_LAN"]})
    assert bad_reason.status_code in {409, 422}
    assert stack.registry_store.state.flags == {}


def test_approval_uses_principal_identity_etag_and_state_gate(stack: Platform) -> None:
    _, _, flag = stack.two_reporter_flag()
    path = f"/console/risk-flags/{flag['flag_id']}/approve"
    forged = stack.staff("POST", path, headers={"If-Match": flag["etag"]}, json={"review_note": "ok", "approved_by": "someone-else"})
    assert forged.status_code == 422
    missing = stack.staff("POST", path, json={"review_note": "ok"})
    assert not missing.is_success
    assert_envelope(missing)
    stale = stack.staff("POST", path, headers={"If-Match": '"99"'}, json={"review_note": "ok"})
    assert stale.status_code == 409
    assert error_code(stale) == "STALE_RESOURCE"
    scoped = stack.staff("POST", path, token=RISK_ONLY_TOKEN, headers={"If-Match": flag["etag"]}, json={"review_note": "ok"})
    approved = data_of(scoped)
    assert approved["status"] == "approved"
    assert approved["approved_by"] == "staff-risk"
    assert approved["approved_at"]
    again = stack.staff("POST", path, headers={"If-Match": approved["etag"]}, json={"review_note": "ok"})
    assert again.status_code == 409
    assert error_code(again) in {"INVALID_CASE_STATE", "STALE_RESOURCE", "INVALID_REQUEST"} or again.status_code == 409
    rejected_after = stack.decide_flag(approved, "reject")
    assert rejected_after.status_code == 409
    assert decision_of(stack) == "warn"


def test_risk_flag_listing_is_masked_filterable_and_hides_fingerprints(stack: Platform) -> None:
    _, _, flag = stack.two_reporter_flag()
    stack.approve_flag(flag)
    listed = stack.staff("GET", "/console/risk-flags?status=approved&risk_level=high")
    data = data_of(listed)
    assert [item["flag_id"] for item in data["items"]] == [flag["flag_id"]]
    item = data["items"][0]
    assert item["masked_value"] == "VCB •••• 5678"
    assert ACCOUNT_NUMBER not in listed.text
    assert "fingerprint" not in listed.text
    assert data_of(stack.staff("GET", "/console/risk-flags?status=pending"))["items"] == []
    assert data_of(stack.staff("GET", "/console/risk-flags?status=revoked"))["items"] == []


def test_public_appeal_is_idempotent_leaks_nothing_and_has_no_read_endpoint(stack: Platform) -> None:
    warned_stack(stack)
    reference = data_of(stack.check_account())["appeal_reference"]
    created = submit_appeal(stack, reference)
    data = data_of(created, 201)
    assert set(data) == {"appeal_id", "receipt", "status", "created_at"}
    assert data["status"] == "open"
    assert re.fullmatch(r"GV-APL-[A-Z0-9]{6,12}", data["receipt"])
    replay = data_of(submit_appeal(stack, reference), 201)
    assert replay == data
    assert len(stack.registry_store.state.appeals) == 1
    different = submit_appeal(stack, reference, key="appeal-key-0002")
    assert data_of(different, 201)["receipt"] != data["receipt"]
    assert stack.client.get(f"{API}/appeals/{data['appeal_id']}").status_code in {404, 405}
    assert stack.client.get(f"{API}/appeals").status_code in {404, 405}
    assert stack.client.post(f"{API}/appeals", json={}).status_code in {400, 422}


@pytest.mark.parametrize(
    "reference",
    ["", "gv_appeal_ref_", "gv_appeal_ref_forged.signature", "not-a-reference-at-all-1234567890", "gv_case_" + "A" * 43],
)
def test_forged_or_foreign_appeal_references_are_rejected_without_a_record(stack: Platform, reference: str) -> None:
    warned_stack(stack)
    response = submit_appeal(stack, reference)
    assert response.status_code == 422
    assert error_code(response) in {"APPEAL_REFERENCE_INVALID", "VALIDATION_ERROR"}
    assert stack.registry_store.state.appeals == {}


def test_appeal_reference_expires_with_time(stack: Platform) -> None:
    warned_stack(stack)
    reference = data_of(stack.check_account())["appeal_reference"]
    stack.casework.clock.advance(timedelta(days=31))
    response = submit_appeal(stack, reference)
    assert response.status_code == 422
    assert error_code(response) == "APPEAL_REFERENCE_INVALID"


def test_appeal_review_is_scoped_and_email_is_only_visible_to_appeal_reviewers(stack: Platform) -> None:
    warned_stack(stack)
    reference = data_of(stack.check_account())["appeal_reference"]
    submit_appeal(stack, reference)
    assert stack.staff("GET", "/console/appeals", token=STAFF_READ_ONLY_TOKEN).status_code == 403
    assert stack.staff("GET", "/console/appeals", token=RISK_ONLY_TOKEN).status_code == 403
    listed = stack.staff("GET", "/console/appeals", token=APPEAL_ONLY_TOKEN)
    item = data_of(listed)["items"][0]
    assert item["contact_email"] == "owner@example.com"
    assert item["status"] == "open"
    assert data_of(stack.staff("GET", "/console/appeals?status=resolved"))["items"] == []


def test_resolving_an_appeal_revokes_the_flag_and_the_warning_stops(stack: Platform) -> None:
    _, _, flag, _ = warned_stack(stack)
    reference = data_of(stack.check_account())["appeal_reference"]
    submit_appeal(stack, reference)
    appeal = data_of(stack.staff("GET", "/console/appeals"))["items"][0]
    path = f"/console/appeals/{appeal['appeal_id']}/resolve"
    body = {"resolution_note": "Đã xác minh cảnh báo không còn đủ căn cứ."}
    assert stack.staff("POST", path, token=RISK_ONLY_TOKEN, headers={"If-Match": appeal["etag"]}, json=body).status_code == 403
    assert decision_of(stack) == "warn"
    assert stack.staff("POST", path, json=body, headers={"If-Match": '"77"'}).status_code == 409
    resolved = data_of(stack.staff("POST", path, headers={"If-Match": appeal["etag"]}, json=body))
    assert resolved["appeal"]["status"] == "resolved"
    assert resolved["appeal"]["resolved_at"]
    assert resolved["flag"]["status"] == "revoked"
    assert decision_of(stack) == "no_match"
    flags = data_of(stack.staff("GET", "/console/risk-flags"))["items"]
    assert [(item["flag_id"], item["status"]) for item in flags] == [(flag["flag_id"], "revoked")]
    closed = stack.staff("POST", path, headers={"If-Match": resolved["appeal"]["etag"]}, json=body)
    assert closed.status_code == 409
    assert data_of(stack.staff("GET", "/console/appeals?status=resolved"))["items"][0]["appeal_id"] == appeal["appeal_id"]


def test_rejecting_an_appeal_keeps_the_warning(stack: Platform) -> None:
    warned_stack(stack)
    submit_appeal(stack, data_of(stack.check_account())["appeal_reference"])
    appeal = data_of(stack.staff("GET", "/console/appeals"))["items"][0]
    rejected = stack.staff(
        "POST",
        f"/console/appeals/{appeal['appeal_id']}/reject",
        headers={"If-Match": appeal["etag"]},
        json={"resolution_note": "Các báo cáo hỗ trợ vẫn còn hiệu lực."},
    )
    assert data_of(rejected)["status"] == "rejected"
    assert decision_of(stack) == "warn"
    flags = data_of(stack.staff("GET", "/console/risk-flags"))["items"]
    assert flags[0]["status"] == "approved"
    missing_note = stack.staff("POST", f"/console/appeals/{uuid4()}/reject", json={})
    assert missing_note.status_code == 422


def test_appeal_content_never_reaches_logs(stack: Platform, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    warned_stack(stack)
    reference = data_of(stack.check_account())["appeal_reference"]
    submit_appeal(stack, reference)
    stack.staff("GET", "/console/appeals")
    for record in caplog.records:
        rendered = record.getMessage() + repr(vars(record))
        for secret in ("owner@example.com", "Owner@Example.com", APPEAL_TEXT, reference, ACCOUNT_NUMBER):
            assert secret not in rendered


def test_deleting_supporting_cases_stops_the_warning_without_waiting_for_cleanup(stack: Platform) -> None:
    first, second, _, _ = warned_stack(stack)
    assert decision_of(stack) == "warn"
    assert first.delete().status_code == 200
    assert stack.component_of(second)["case_count"] == 1
    assert stack.staff("GET", f"/console/cases/{first.case_id}").status_code == 404
    assert second.delete().status_code == 200
    assert decision_of(stack) == "no_match"
    assert data_of(stack.staff("GET", "/console/cases"))["items"] == []


def test_manual_deletion_of_all_supporting_cases_revokes_the_approved_flag_immediately(stack: Platform) -> None:
    first, second, flag, _ = warned_stack(stack)
    first.delete()
    second.delete()
    flags = data_of(stack.staff("GET", "/console/risk-flags"))["items"]
    assert [(item["flag_id"], item["status"]) for item in flags] == [(flag["flag_id"], "revoked")]


def test_expiry_stops_warnings_immediately_and_worker_revokes_the_flag(stack: Platform) -> None:
    _, _, flag, _ = warned_stack(stack)
    assert decision_of(stack) == "warn"
    stack.casework.clock.advance(timedelta(hours=24, seconds=1))
    assert decision_of(stack) == "no_match"
    assert data_of(stack.staff("GET", "/console/cases"))["items"] == []
    assert asyncio.run(worker.delete_expired_case_data()) == 2
    flags = data_of(stack.staff("GET", "/console/risk-flags"))["items"]
    assert [(item["flag_id"], item["status"]) for item in flags] == [(flag["flag_id"], "revoked")]
    assert stack.casework.store.state.cases == {}
    assert stack.storage_objects() == {}
    assert stack.casework.store.state.entities == {} or all(
        entity.id not in {link.entity_id for link in stack.casework.store.state.links}
        for entity in stack.casework.store.state.entities.values()
    )


def test_flag_sweep_job_revokes_approved_flags_that_lost_all_support(stack: Platform) -> None:
    _, _, flag, _ = warned_stack(stack)
    state = stack.casework.store.state
    state.links.clear()
    state.cases.clear()
    assert decision_of(stack) == "no_match"
    assert data_of(stack.staff("GET", "/console/risk-flags?status=approved"))["items"][0]["flag_id"] == flag["flag_id"]
    assert asyncio.run(worker.reconcile_approved_flags()) == 1
    assert data_of(stack.staff("GET", "/console/risk-flags?status=revoked"))["items"][0]["flag_id"] == flag["flag_id"]
    assert asyncio.run(worker.reconcile_approved_flags()) == 0


def test_expired_flag_stops_warning(stack: Platform) -> None:
    first = stack.ready_case()
    stack.ready_case()
    component = stack.component_of(first)
    created = stack.staff(
        "POST",
        "/console/risk-flags",
        headers={"Idempotency-Key": "flag-expiry-001"},
        json={
            "entity_id": stack.recipient_entity_id(first),
            "risk_level": "medium",
            "reason_codes": REASON_CODES,
            "expires_at": "2026-11-29T08:00:00Z",
            "component_version": component["component_version"],
        },
    )
    stack.approve_flag(data_of(created, 201))
    assert decision_of(stack) == "warn"
    stack.casework.clock.advance(timedelta(hours=2))
    assert decision_of(stack) == "no_match"


def test_reopened_case_leaves_the_graph_and_queue_until_it_is_confirmed_again(stack: Platform) -> None:
    first, second, _, _ = warned_stack(stack)
    transaction = first.review()["transactions"][0]
    patched = first.call(
        "PATCH",
        f"/transactions/{transaction['id']}",
        json={"amount_vnd": transaction["amount_vnd"] + 1},
        headers={"If-Match": f'"{transaction["version"]}"'},
    )
    assert patched.status_code == 200
    assert data_of(first.call("GET"))["status"] != "ready"
    assert stack.staff("GET", f"/console/cases/{first.case_id}").status_code == 404
    queue = data_of(stack.staff("GET", "/console/cases"))
    assert [item["case_id"] for item in queue["items"]] == [second.case_id]
    component = stack.component_of(second)
    assert component["case_count"] == 1
    assert component["entities"][0]["supporting_case_count"] == 1
    warning = data_of(stack.check_account())
    assert warning["decision"] == "warn"
    assert warning["reason_codes"] == ["APPROVED_RISK_FLAG"]
    assert "start_processing" in data_of(first.call("GET"))["allowed_actions"]
    assert data_of(first.process("reprocess-key-0001"))["status"] == "needs_review"
    assert data_of(first.call("POST", "/confirm"))["totals"]["loss_vnd"] == 6_440_001
    assert stack.component_of(second)["case_count"] == 2


def test_graph_and_warning_use_the_user_corrected_account_not_the_raw_model_output(stack: Platform) -> None:
    misread = "970412345679"
    victim = stack.create_case()
    image = png_bytes(b"misread-account")
    stack.vision.script(image, vision_payload(account_number=misread))
    victim.upload(image)
    victim.process()
    for key in ("victim.full_name", "victim.phone"):
        assert victim.confirm_field(victim.field(key)).status_code == 200
    account_field = victim.field("recipient.account_number")
    corrected = victim.call(
        "PATCH",
        f"/fields/{account_field['id']}",
        json={"action": "confirm", "confirmed_value": {"account_number": ACCOUNT_NUMBER, "bank_code": BANK_CODE}},
        headers={"If-Match": f'"{account_field["version"]}"'},
    )
    assert corrected.status_code == 200
    victim.confirm_transactions()
    assert victim.call("POST", "/confirm").status_code == 200
    other = stack.ready_case()
    component = stack.component_of(other)
    assert component["case_count"] == 2
    assert {item["case_id"] for item in component["cases"]} == {victim.case_id, other.case_id}
    flag = stack.create_flag(other)
    stack.approve_flag(flag)
    assert decision_of(stack, ACCOUNT_NUMBER) == "warn"
    assert decision_of(stack, misread) == "no_match"
