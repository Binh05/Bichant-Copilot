import logging

import pytest

from app.core.exceptions import AppException, ErrorCode
from app.features.investigation.tests.fakes import World, build_world, uid
from app.features.investigation.tests.support import (
    COMPONENT,
    FULL_TOKEN,
    PARTNER_KEY,
    assert_envelope,
    bearer,
    build_client,
    error_code,
)

SECRET_TEXT = "provider-secret-stack-trace SELECT * FROM cases password=hunter2"
ACCOUNT = "970412345678"
EMAIL = "victim.private@example.com"
PHONE = "0912345678"

READ_CALLS = [
    ("GET", "/console/cases", None),
    ("GET", f"/console/cases/{uid(1)}", None),
    ("GET", f"/console/cases/{uid(1)}/component", None),
    ("POST", f"/console/cases/{uid(1)}/component/brief", {"component_version": COMPONENT}),
    ("GET", "/console/risk-flags", None),
    ("GET", "/console/appeals", None),
]


def seeded() -> World:
    world = build_world()
    entity = world.casework.add_entity(1, "VCB •••• 1234")
    world.casework.add_case(1, links={entity: ("recipient",)})
    return world


def call(world: World, method: str, path: str, body):
    headers = {**bearer(FULL_TOKEN), "If-Match": '"1"', "Idempotency-Key": "idem-key-0001"}
    return build_client(world).request(method, f"/api/v1{path}", json=body, headers=headers)


def assert_generic_failure(response, status: int, code: str) -> None:
    body = assert_envelope(response)
    assert response.status_code == status
    assert body["error"]["code"] == code
    assert body["error"]["details"] == []
    for leaked in ("hunter2", "SELECT", "Traceback", "cases", ACCOUNT, EMAIL):
        assert leaked not in response.text


@pytest.mark.parametrize(("method", "path", "body"), [call for call in READ_CALLS if "appeals" not in call[1]])
def test_unexpected_casework_failure_is_a_generic_500(method, path, body) -> None:
    world = seeded()
    world.registry.seed_flag(next(iter(world.casework.entities)))
    world.casework.fail = RuntimeError(SECRET_TEXT)
    assert_generic_failure(call(world, method, path, body), 500, ErrorCode.INTERNAL_SERVER_ERROR.value)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/console/risk-flags", None),
        ("GET", "/console/appeals", None),
        ("GET", "/console/cases", None),
        ("POST", f"/console/risk-flags/{uid(1)}/approve", {}),
        ("POST", f"/console/risk-flags/{uid(1)}/reject", {"reason": "khong du"}),
        ("POST", f"/console/risk-flags/{uid(1)}/revoke", {"reason": "khong du"}),
        ("POST", f"/console/appeals/{uid(1)}/resolve", {"resolution_note": "ok"}),
        ("POST", f"/console/appeals/{uid(1)}/reject", {"resolution_note": "ok"}),
    ],
)
def test_unexpected_registry_failure_is_a_generic_500(method, path, body) -> None:
    world = seeded()
    world.registry.fail = RuntimeError(SECRET_TEXT)
    response = call(world, method, path, body)
    assert_generic_failure(response, 500, ErrorCode.INTERNAL_SERVER_ERROR.value)


def test_create_flag_unexpected_failure_is_a_generic_500() -> None:
    world = seeded()
    entity = next(iter(world.casework.entities))
    world.registry.fail = RuntimeError(SECRET_TEXT)
    body = {
        "entity_id": str(entity),
        "risk_level": "high",
        "reason_codes": ["MULTIPLE_REPORTS"],
        "component_version": COMPONENT,
    }
    response = call(world, "POST", "/console/risk-flags", body)
    assert_generic_failure(response, 500, ErrorCode.INTERNAL_SERVER_ERROR.value)


def test_provider_app_exceptions_keep_their_own_code_and_status() -> None:
    world = seeded()
    world.casework.fail = AppException(ErrorCode.DATABASE_UNAVAILABLE)
    response = call(world, "GET", "/console/cases", None)
    assert_generic_failure(response, 503, ErrorCode.DATABASE_UNAVAILABLE.value)
    world.casework.fail = None
    world.registry.fail = AppException(ErrorCode.SERVICE_UNAVAILABLE)
    assert_generic_failure(call(world, "GET", "/console/appeals", None), 503, ErrorCode.SERVICE_UNAVAILABLE.value)


def test_unhandled_failures_do_not_leak_pii_or_credentials_into_logs(caplog: pytest.LogCaptureFixture) -> None:
    world = seeded()
    caplog.set_level(logging.DEBUG)
    world.casework.fail = RuntimeError(f"{SECRET_TEXT} {ACCOUNT} {EMAIL} {PHONE} Bearer {FULL_TOKEN}")
    response = call(world, "GET", f"/console/cases/{uid(1)}", None)
    assert response.status_code == 500
    build_client(world).get("/api/v1/console/cases", headers={"Authorization": f"Bearer {PARTNER_KEY}"})
    build_client(world).get("/api/v1/console/cases", headers=bearer("wrong-" + "x" * 40))
    rendered = caplog.text + "".join(str(record.__dict__) for record in caplog.records)
    for sensitive in (ACCOUNT, EMAIL, PHONE, FULL_TOKEN, PARTNER_KEY, "hunter2"):
        assert sensitive not in rendered


def test_normal_requests_emit_no_application_logs_with_case_data(caplog: pytest.LogCaptureFixture) -> None:
    world = seeded()
    world.registry.seed_flag(next(iter(world.casework.entities)))
    world.registry.seed_appeal(next(iter(world.registry.flags)), email=EMAIL)
    caplog.set_level(logging.DEBUG)
    for method, path, body in READ_CALLS[:3] + READ_CALLS[4:]:
        call(world, method, path, body)
    investigation_records = [record for record in caplog.records if record.name.startswith("app.features.investigation")]
    assert investigation_records == []
    assert EMAIL not in caplog.text and "VCB" not in caplog.text


def test_unknown_route_and_method_use_the_standard_envelope() -> None:
    client = build_client(seeded())
    missing = client.get("/api/v1/console/nothing", headers=bearer())
    assert missing.status_code == 404 and error_code(missing) == "RESOURCE_NOT_FOUND"
    wrong_method = client.delete("/api/v1/console/cases", headers=bearer())
    assert wrong_method.status_code == 405 and error_code(wrong_method) == "METHOD_NOT_ALLOWED"
    assert wrong_method.headers["Allow"]


def test_every_response_carries_the_request_id_header() -> None:
    client = build_client(seeded())
    response = client.get("/api/v1/console/cases", headers={**bearer(), "X-Request-ID": "req-test-0001"})
    assert response.headers["X-Request-ID"] == "req-test-0001"
    assert response.json()["meta"]["request_id"] == "req-test-0001"
