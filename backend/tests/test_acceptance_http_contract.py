import logging
import re
from uuid import uuid4

import pytest
from acceptance_support import (
    APPEAL_ONLY_TOKEN,
    PARTNER_HEADERS,
    READ_ONLY_HEADERS,
    RISK_ONLY_TOKEN,
    STAFF_HEADERS,
    STAFF_READ_ONLY_TOKEN,
    STAFF_TOKEN,
    Platform,
    assert_envelope,
    data_of,
    error_code,
    png_bytes,
)
from foundation_support import PARTNER_KEY
from integration_support import route_inventory

API = "/api/v1"
ALL_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
SECRET_MARKER = "postgres://leaky-user:leaky-password@internal-host/private"
FILE_ROUTE = f"{API}/files/{{token}}"


def concrete(path: str) -> str:
    return re.sub(r"\{token\}", "not-a-token", re.sub(r"\{[a-z_]+\}", lambda _: str(uuid4()), path))


def inventory(stack: Platform) -> list[tuple[str, str]]:
    return sorted(route_inventory(stack.app))


def kind_of(path: str) -> str:
    if path.startswith(f"{API}/console/"):
        return "staff"
    if path.startswith(f"{API}/cases/"):
        return "case"
    if path == f"{API}/risk-checks/accounts":
        return "partner"
    return "public"


def test_inventory_covers_documented_surface_and_every_kind(stack: Platform) -> None:
    kinds = {kind_of(path) for _, path in inventory(stack)}
    assert kinds == {"staff", "case", "partner", "public"}
    assert len(inventory(stack)) >= 41


@pytest.mark.parametrize("method_index", range(5))
def test_unsupported_methods_on_every_route_return_405_envelope(stack: Platform, method_index: int) -> None:
    method = ALL_METHODS[method_index]
    routes = inventory(stack)
    allowed_by_path: dict[str, set[str]] = {}
    for route_method, path in routes:
        allowed_by_path.setdefault(path, set()).add(route_method)
    exercised = 0
    for path, allowed in sorted(allowed_by_path.items()):
        if method in allowed or (method == "DELETE" and path.endswith(("/evidence/images", "/evidence/text"))):
            continue
        response = stack.client.request(method, concrete(path), headers={"X-Request-ID": "request_405_check"})
        assert response.status_code == 405, (method, path)
        assert error_code(response) == "METHOD_NOT_ALLOWED"
        assert response.headers["X-Request-ID"] == "request_405_check"
        advertised = set(response.headers["Allow"].replace(" ", "").split(","))
        assert advertised
        assert advertised <= allowed | {"HEAD"}
        exercised += 1
    assert exercised > 0


def test_every_protected_route_requires_credentials_before_touching_data(stack: Platform) -> None:
    baseline_rows = len(stack.casework.store.state.cases)
    checked = 0
    for method, path in inventory(stack):
        kind = kind_of(path)
        if kind == "public":
            continue
        response = stack.client.request(method, concrete(path))
        assert response.status_code == 401, (method, path, response.text)
        assert error_code(response) == "AUTHENTICATION_REQUIRED", (method, path)
        checked += 1
    protected = [route for route in inventory(stack) if kind_of(route[1]) != "public"]
    assert checked == len(protected)
    assert checked >= 35
    assert len(stack.casework.store.state.cases) == baseline_rows
    assert stack.registry_store.state.flags == {}


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer wrong-token-value"},
        {"Authorization": "Basic abc"},
        {"Authorization": f"Bearer {PARTNER_KEY}"},
    ],
)
def test_staff_routes_reject_invalid_or_foreign_credentials(stack: Platform, headers: dict[str, str]) -> None:
    for method, path in inventory(stack):
        if kind_of(path) != "staff":
            continue
        response = stack.client.request(method, concrete(path), headers=headers)
        assert response.status_code == 401, (method, path)
        assert error_code(response) in {"INVALID_CREDENTIAL", "AUTHENTICATION_REQUIRED"}
        assert "wrong-token-value" not in response.text
        assert response.headers.get("WWW-Authenticate") == "Bearer"


def test_partner_route_rejects_staff_and_case_credentials(stack: Platform) -> None:
    victim = stack.create_case()
    body = {"account_number": "970412345678", "bank_code": "VCB"}
    for headers in (
        {"X-API-Key": STAFF_TOKEN},
        {"X-API-Key": victim.token},
        {"Authorization": f"Bearer {PARTNER_KEY}"},
        {"X-API-Key": "nope"},
    ):
        response = stack.client.post(f"{API}/risk-checks/accounts", json=body, headers=headers)
        assert response.status_code == 401
        assert error_code(response) in {"INVALID_CREDENTIAL", "AUTHENTICATION_REQUIRED"}


def test_staff_scope_matrix_is_enforced_on_every_console_route(stack: Platform) -> None:
    flag_id, appeal_id, case_id = uuid4(), uuid4(), uuid4()
    staff_requests = [
        ("GET", "/console/cases", "console:read", None),
        ("GET", f"/console/cases/{case_id}", "console:read", None),
        ("GET", f"/console/cases/{case_id}/component", "console:read", None),
        ("POST", f"/console/cases/{case_id}/component/brief", "console:read", {"component_version": "sha256:x"}),
        ("GET", "/console/risk-flags", "risk:review", None),
        ("POST", "/console/risk-flags", "risk:review", {"entity_id": str(uuid4()), "risk_level": "high", "reason_codes": ["MULTIPLE_REPORTS"], "component_version": "sha256:x"}),
        ("POST", f"/console/risk-flags/{flag_id}/approve", "risk:review", {}),
        ("POST", f"/console/risk-flags/{flag_id}/reject", "risk:review", {"reason": "x"}),
        ("POST", f"/console/risk-flags/{flag_id}/revoke", "risk:review", {"reason": "x"}),
        ("GET", "/console/appeals", "appeal:review", None),
        ("POST", f"/console/appeals/{appeal_id}/resolve", "appeal:review", {"resolution_note": "x"}),
        ("POST", f"/console/appeals/{appeal_id}/reject", "appeal:review", {"resolution_note": "x"}),
    ]
    tokens = {
        "readonly": (STAFF_READ_ONLY_TOKEN, {"console:read"}),
        "risk": (RISK_ONLY_TOKEN, {"console:read", "risk:review"}),
        "appeal": (APPEAL_ONLY_TOKEN, {"appeal:review"}),
    }
    for label, (token, scopes) in tokens.items():
        for method, path, scope, body in staff_requests:
            response = stack.staff(
                method,
                path,
                token=token,
                headers={"Idempotency-Key": "scope-matrix-key-1", "If-Match": '"1"'},
                **({} if body is None else {"json": body}),
            )
            if scope in scopes:
                assert response.status_code != 403, (label, method, path)
            else:
                assert response.status_code == 403, (label, method, path, response.text)
                assert error_code(response) == "INSUFFICIENT_SCOPE"
    assert stack.registry_store.state.flags == {}


def test_validation_errors_on_public_routes_use_envelope_without_echoing_input(stack: Platform) -> None:
    secret_account = "9704123456789999"
    cases = [
        ("POST", f"{API}/scam-checks/message", {"json": {"content": ""}}),
        ("POST", f"{API}/scam-checks/message", {"json": {"content": "x", "unexpected": secret_account}}),
        ("GET", f"{API}/emergency-checklist?scenario={secret_account}", {}),
        ("POST", f"{API}/cases", {"json": {"reporter_role": "alien"}, "headers": {"Idempotency-Key": "validation-key-1"}}),
        ("POST", f"{API}/appeals", {"json": {"appeal_reference": secret_account, "contact_email": "not-an-email", "statement": "short"}, "headers": {"Idempotency-Key": "validation-key-2"}}),
        ("POST", f"{API}/risk-checks/accounts", {"json": {"account_number": secret_account}, "headers": PARTNER_HEADERS}),
        ("POST", f"{API}/risk-checks/accounts", {"content": "{not json", "headers": {**PARTNER_HEADERS, "Content-Type": "application/json"}}),
    ]
    for method, path, kwargs in cases:
        response = stack.client.request(method, path, **kwargs)
        assert response.status_code in {400, 422}, (path, response.text)
        body = assert_envelope(response)
        assert body["error"]["code"] in {"VALIDATION_ERROR", "INVALID_REQUEST"}
        assert secret_account not in response.text
        assert "not-an-email" not in response.text


def test_validation_on_case_and_staff_routes_goes_through_envelope(stack: Platform) -> None:
    victim = stack.create_case()
    checks = [
        victim.call("PATCH", f"/fields/{uuid4()}", json={"action": "explode"}, headers={"If-Match": '"1"'}),
        victim.call("POST", "/evidence/text", json={"content": "   "}),
        victim.call("POST", "/documents", key="doc-validation-key", json={"document_types": ["virus"]}),
        victim.call("PATCH", f"/action-items/{uuid4()}", json={"status": "pending"}, headers={"If-Match": '"1"'}),
        victim.call("GET", "/evidence/not-a-uuid/content"),
        stack.staff("GET", "/console/cases?limit=0"),
        stack.staff("GET", "/console/cases?min_urgent_score=101"),
        stack.staff("GET", "/console/cases/not-a-uuid"),
        stack.staff("POST", "/console/risk-flags", headers={"Idempotency-Key": "validation-key-9"}, json={"entity_id": "x"}),
    ]
    for response in checks:
        assert response.status_code == 422, response.text
        assert error_code(response) == "VALIDATION_ERROR"


def test_unknown_routes_return_404_envelope_and_no_event_surface_exists(stack: Platform) -> None:
    for path in (
        f"{API}/events",
        f"{API}/cases/{uuid4()}/events",
        f"{API}/stream",
        f"{API}/progress",
        "/events",
        "/ws",
        "/openapi.json",
        "/docs",
    ):
        response = stack.client.get(path, headers={"Authorization": f"Bearer {STAFF_TOKEN}"})
        assert response.status_code == 404, path
        assert error_code(response) == "RESOURCE_NOT_FOUND"
        assert "text/event-stream" not in response.headers["content-type"]


def test_request_id_is_echoed_or_replaced_identically_for_every_outcome(stack: Platform) -> None:
    victim = stack.create_case()
    outcomes = [
        stack.client.get(f"{API}/emergency-checklist", headers={"X-Request-ID": "req_success_0001"}),
        stack.client.post(f"{API}/scam-checks/message", json={}, headers={"X-Request-ID": "req_validation_01"}),
        stack.client.get(f"{API}/console/cases", headers={"X-Request-ID": "req_auth_000001"}),
        stack.client.get(f"{API}/console/cases", headers={**READ_ONLY_HEADERS, "X-Request-ID": "req_ok_00000001"}),
        stack.client.get(f"{API}/cases/{uuid4()}", headers={"Authorization": f"Bearer {victim.token}", "X-Request-ID": "req_notfound_001"}),
        stack.client.delete(f"{API}/emergency-checklist", headers={"X-Request-ID": "req_method_00001"}),
        stack.client.get(f"{API}/nowhere", headers={"X-Request-ID": "req_missing_0001"}),
    ]
    expected = [
        "req_success_0001",
        "req_validation_01",
        "req_auth_000001",
        "req_ok_00000001",
        "req_notfound_001",
        "req_method_00001",
        "req_missing_0001",
    ]
    for response, request_id in zip(outcomes, expected, strict=True):
        assert response.headers["X-Request-ID"] == request_id
        assert assert_envelope(response)["meta"]["request_id"] == request_id
    unsafe = stack.client.get(f"{API}/emergency-checklist", headers={"X-Request-ID": "bad id\twith space"})
    assert assert_envelope(unsafe)["meta"]["request_id"].startswith("req_")
    assert unsafe.headers["X-Request-ID"] == unsafe.json()["meta"]["request_id"]


def test_unexpected_errors_in_every_feature_become_generic_500_without_leaks(
    stack: Platform,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def explode(*_: object, **__: object) -> None:
        raise RuntimeError(SECRET_MARKER)

    victim = stack.create_case()
    monkeypatch.setattr(stack.runtime.storage, "put", explode)
    monkeypatch.setattr("app.features.investigation.infrastructure.casework_gateway.list_confirmed_cases", explode)
    monkeypatch.setattr("app.features.risk_registry.infrastructure.casework_gateway.find_confirmed_bank_account", explode)
    monkeypatch.setattr("app.features.safety.service.check_message", lambda _: (_ for _ in ()).throw(RuntimeError(SECRET_MARKER)))
    caplog.set_level(logging.DEBUG)
    responses = [
        victim.upload(png_bytes(b"boom")),
        stack.staff("GET", "/console/cases"),
        stack.check_account(),
        stack.client.post(f"{API}/scam-checks/message", json={"content": "xin chao"}),
    ]
    for response in responses:
        assert response.status_code == 500, response.text
        body = assert_envelope(response)
        assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
        assert body["error"]["details"] == []
        assert "leaky" not in response.text
        assert "Traceback" not in response.text
    for record in caplog.records:
        assert "leaky-password" not in record.getMessage()
        assert "leaky-password" not in repr(vars(record))
    assert not stack.runtime.storage.objects


def test_delete_endpoints_return_200_envelope_with_deleted_flag_never_204(stack: Platform) -> None:
    victim = stack.create_case()
    upload = data_of(victim.upload(png_bytes(b"to-delete")), 201)
    evidence_id = upload["created"][0]["id"]
    removed_evidence = victim.call("DELETE", f"/evidence/{evidence_id}")
    assert removed_evidence.status_code == 200
    assert data_of(removed_evidence)["deleted"] is True
    removed_case = victim.delete()
    assert removed_case.status_code == 200
    assert data_of(removed_case)["deleted"] is True
    assert removed_case.content
    assert error_code(victim.call("GET")) == "CASE_NOT_FOUND"


def test_every_json_response_is_application_json_with_security_headers(stack: Platform) -> None:
    victim = stack.create_case()
    responses = [
        stack.client.get(f"{API}/emergency-checklist"),
        stack.client.get(f"{API}/console/cases", headers=STAFF_HEADERS),
        victim.call("GET"),
        stack.check_account(),
        stack.client.get("/health/live"),
        stack.client.get(f"{API}/missing"),
    ]
    for response in responses:
        assert response.headers["content-type"].split(";")[0] == "application/json"
        assert "problem+json" not in response.headers["content-type"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Cache-Control"] == "no-store"
        assert_envelope(response)


def test_public_and_partner_rate_limits_return_429_envelope_with_retry_after(limited_stack: Platform) -> None:
    for attempt in range(2):
        data_of(
            limited_stack.client.post(
                f"{API}/cases",
                json={"reporter_role": "victim", "helper_info": None, "consent": {"accepted": True, "version": "2026-11-29"}},
                headers={"Idempotency-Key": f"rate-limit-key-{attempt}"},
            ),
            201,
        )
    limited = limited_stack.client.post(
        f"{API}/cases",
        json={"reporter_role": "victim", "helper_info": None, "consent": {"accepted": True, "version": "2026-11-29"}},
        headers={"Idempotency-Key": "rate-limit-key-3"},
    )
    assert limited.status_code == 429
    assert error_code(limited) == "RATE_LIMITED"
    assert int(limited.headers["Retry-After"]) >= 1
    for _ in range(2):
        assert limited_stack.check_account().status_code == 200
    partner_limited = limited_stack.check_account()
    assert partner_limited.status_code == 429
    assert error_code(partner_limited) == "RATE_LIMITED"
    assert int(partner_limited.headers["Retry-After"]) >= 1
    assert len(limited_stack.casework.store.state.cases) == 2


def test_credentials_of_one_kind_never_unlock_another_surface(stack: Platform) -> None:
    victim = stack.create_case()
    foreign_case_headers = {"Authorization": f"Bearer {victim.token}"}
    for path in ("/console/cases", "/console/risk-flags", "/console/appeals", f"/console/cases/{victim.case_id}"):
        assert stack.client.get(f"{API}{path}", headers=foreign_case_headers).status_code == 401
        assert stack.client.get(f"{API}{path}", headers={"X-API-Key": PARTNER_KEY}).status_code == 401
    for token in (STAFF_TOKEN, PARTNER_KEY):
        response = stack.client.get(f"{API}/cases/{victim.case_id}", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code in {401, 404}
        assert_envelope(response)
    assert data_of(victim.call("GET"))["id"] == victim.case_id


def test_scam_check_content_limit_is_enforced_at_the_boundary(stack: Platform) -> None:
    accepted = stack.client.post(f"{API}/scam-checks/message", json={"content": "a" * 10_000})
    assert accepted.status_code == 200
    rejected = stack.client.post(f"{API}/scam-checks/message", json={"content": "a" * 10_001})
    assert rejected.status_code == 422
    assert error_code(rejected) == "VALIDATION_ERROR"
    assert "aaaa" not in rejected.text
