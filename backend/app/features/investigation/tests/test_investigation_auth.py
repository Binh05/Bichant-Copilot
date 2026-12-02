import pytest

from app.features.investigation.tests.fakes import build_world, uid
from app.features.investigation.tests.support import (
    APPEAL_TOKEN,
    COMPONENT,
    CONSOLE_TOKEN,
    FULL_TOKEN,
    PARTNER_KEY,
    RISK_TOKEN,
    assert_envelope,
    bearer,
    build_client,
    error_code,
)

CASE = uid(1)
FLAG = uid(2)
APPEAL = uid(3)
ROUTES = [
    ("GET", "/console/cases", None, "console"),
    ("GET", f"/console/cases/{CASE}", None, "console"),
    ("GET", f"/console/cases/{CASE}/component", None, "console"),
    ("POST", f"/console/cases/{CASE}/component/brief", {"component_version": COMPONENT}, "console"),
    ("GET", "/console/risk-flags", None, "risk"),
    (
        "POST",
        "/console/risk-flags",
        {
            "case_id": str(CASE),
            "entity_id": str(uid(9)),
            "risk_level": "high",
            "reason_codes": ["MULTIPLE_REPORTS"],
            "component_version": COMPONENT,
        },
        "risk",
    ),
    ("POST", f"/console/risk-flags/{FLAG}/approve", {}, "risk"),
    ("POST", f"/console/risk-flags/{FLAG}/reject", {"reason": "khong du can cu"}, "risk"),
    ("POST", f"/console/risk-flags/{FLAG}/revoke", {"reason": "khong du can cu"}, "risk"),
    ("GET", "/console/appeals", None, "appeal"),
    ("POST", f"/console/appeals/{APPEAL}/resolve", {"resolution_note": "da xac minh"}, "appeal"),
    ("POST", f"/console/appeals/{APPEAL}/reject", {"resolution_note": "van con hieu luc"}, "appeal"),
]
TOKENS = {"console": CONSOLE_TOKEN, "risk": RISK_TOKEN, "appeal": APPEAL_TOKEN}
HEADERS = {"Idempotency-Key": "idem-key-0001", "If-Match": '"1"'}


def send(client, method, path, body, headers):
    return client.request(method, f"/api/v1{path}", json=body, headers=headers)


@pytest.mark.parametrize(("method", "path", "body", "scope"), ROUTES)
def test_missing_credential_is_rejected_before_validation(method, path, body, scope) -> None:
    client = build_client(build_world())
    response = send(client, method, path, {"unexpected": 1} if body is not None else None, {})
    assert response.status_code == 401
    assert error_code(response) == "AUTHENTICATION_REQUIRED"
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(("method", "path", "body", "scope"), ROUTES)
def test_invalid_credentials_are_rejected(method, path, body, scope) -> None:
    client = build_client(build_world())
    for headers in (bearer("not-a-real-token-" + "x" * 32), {"Authorization": "Basic abc"}, {"X-API-Key": PARTNER_KEY}):
        response = send(client, method, path, body, headers)
        assert response.status_code == 401, headers
        assert error_code(response) in {"INVALID_CREDENTIAL", "AUTHENTICATION_REQUIRED"}


def test_partner_key_is_not_accepted_as_staff_bearer() -> None:
    client = build_client(build_world())
    response = client.get("/api/v1/console/cases", headers=bearer(PARTNER_KEY))
    assert response.status_code == 401
    assert error_code(response) == "INVALID_CREDENTIAL"


@pytest.mark.parametrize(("method", "path", "body", "scope"), ROUTES)
def test_each_route_only_accepts_its_own_scope(method, path, body, scope) -> None:
    client = build_client(build_world())
    for name, token in TOKENS.items():
        response = send(client, method, path, body, {**bearer(token), **HEADERS})
        if name == scope:
            assert response.status_code not in {401, 403}, (path, name)
        else:
            assert response.status_code == 403, (path, name)
            assert error_code(response) == "INSUFFICIENT_SCOPE"


@pytest.mark.parametrize(("method", "path", "body", "scope"), ROUTES)
def test_full_scope_principal_reaches_every_route(method, path, body, scope) -> None:
    client = build_client(build_world())
    response = send(client, method, path, body, {**bearer(FULL_TOKEN), **HEADERS})
    assert response.status_code not in {401, 403}
    assert_envelope(response)


def test_wrong_scope_does_not_touch_upstream_features() -> None:
    world = build_world()
    client = build_client(world)
    client.get("/api/v1/console/risk-flags", headers=bearer(CONSOLE_TOKEN))
    client.get("/api/v1/console/appeals", headers=bearer(RISK_TOKEN))
    client.get("/api/v1/console/cases", headers=bearer(APPEAL_TOKEN))
    assert world.registry.list_calls == []
    assert world.casework.page_calls == 0
