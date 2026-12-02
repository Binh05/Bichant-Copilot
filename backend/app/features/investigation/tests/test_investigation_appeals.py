import logging
from dataclasses import replace
from uuid import UUID

import pytest

from app.features.investigation.tests.fakes import World, build_world, uid
from app.features.investigation.tests.support import (
    APPEAL_TOKEN,
    CONSOLE_TOKEN,
    RISK_TOKEN,
    bearer,
    build_client,
    data_of,
    error_code,
)

URL = "/api/v1/console/appeals"
EMAIL = "owner.private@example.com"


def appeal_world() -> tuple[World, UUID, UUID]:
    world = build_world()
    entity = world.casework.add_entity(1, "VCB •••• 1234")
    world.casework.add_case(1, links={entity: ("recipient",)})
    world.casework.add_case(2, links={entity: ("recipient",)})
    flag = world.registry.seed_flag(entity, status="approved")
    appeal = world.registry.seed_appeal(flag.flag_id, email=EMAIL)
    return world, flag.flag_id, appeal.appeal_id


def decide(world: World, appeal_id, action: str, body: dict, *, if_match: str | None = '"1"', token: str = APPEAL_TOKEN):
    headers = {**bearer(token)}
    if if_match is not None:
        headers["If-Match"] = if_match
    return build_client(world).post(f"{URL}/{appeal_id}/{action}", json=body, headers=headers)


def test_appeal_list_returns_email_only_to_appeal_scope() -> None:
    world, _, appeal_id = appeal_world()
    client = build_client(world)
    allowed = client.get(URL, headers=bearer(APPEAL_TOKEN))
    item = data_of(allowed)["items"][0]
    assert item["appeal_id"] == str(appeal_id)
    assert item["contact_email"] == EMAIL
    assert item["status"] == "open" and item["etag"] == '"1"'
    for token in (CONSOLE_TOKEN, RISK_TOKEN):
        denied = client.get(URL, headers=bearer(token))
        assert denied.status_code == 403
        assert EMAIL not in denied.text
    assert EMAIL not in client.get("/api/v1/console/risk-flags", headers=bearer(RISK_TOKEN)).text
    assert EMAIL not in client.get("/api/v1/console/cases", headers=bearer(CONSOLE_TOKEN)).text


def test_appeal_list_filters_paginates_and_validates() -> None:
    world, flag_id, _ = appeal_world()
    for index in range(1, 5):
        world.registry.seed_appeal(flag_id, status="rejected" if index % 2 else "open", age_minutes=index)
    client = build_client(world)
    only_open = data_of(client.get(f"{URL}?status=open", headers=bearer(APPEAL_TOKEN)))
    assert {item["status"] for item in only_open["items"]} == {"open"}
    seen: list[str] = []
    cursor = None
    while True:
        suffix = f"?limit=2&cursor={cursor}" if cursor else "?limit=2"
        page = data_of(client.get(f"{URL}{suffix}", headers=bearer(APPEAL_TOKEN)))
        seen.extend(item["appeal_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 5
    for query in ("?limit=0", "?limit=101", "?status=" + "z" * 40):
        assert client.get(f"{URL}{query}", headers=bearer(APPEAL_TOKEN)).status_code == 422
    broken = client.get(f"{URL}?cursor=garbage", headers=bearer(APPEAL_TOKEN))
    assert broken.status_code == 400 and error_code(broken) == "INVALID_REQUEST"


def test_resolve_revokes_the_flag_through_the_registry_in_one_call() -> None:
    world, flag_id, appeal_id = appeal_world()
    response = decide(world, appeal_id, "resolve", {"resolution_note": "Đã xác minh cảnh báo không còn căn cứ."})
    data = data_of(response)
    assert data["appeal"]["status"] == "resolved"
    assert data["appeal"]["resolution_note"] == "Đã xác minh cảnh báo không còn căn cứ."
    assert data["appeal"]["resolved_at"] is not None
    assert data["flag"]["status"] == "revoked" and data["flag"]["flag_id"] == str(flag_id)
    assert data["flag"]["masked_value"] == "VCB •••• 1234"
    assert response.headers["ETag"] == data["appeal"]["etag"] == '"2"'
    assert world.registry.flags[flag_id].status == "revoked"
    assert len(world.registry.decisions) == 1
    command = world.registry.decisions[0]
    assert command.reviewer == "staff-appeal" and command.if_match == '"1"'


def test_reject_keeps_the_flag_active() -> None:
    world, flag_id, appeal_id = appeal_world()
    response = decide(world, appeal_id, "reject", {"resolution_note": "Các báo cáo hỗ trợ vẫn còn hiệu lực."})
    data = data_of(response)
    assert data["status"] == "rejected" and data["resolved_at"] is not None
    assert world.registry.flags[flag_id].status == "approved"
    assert world.registry.decisions[0].reviewer == "staff-appeal"


def test_resolve_and_reject_require_the_appeal_scope() -> None:
    world, flag_id, appeal_id = appeal_world()
    for token in (CONSOLE_TOKEN, RISK_TOKEN):
        for action in ("resolve", "reject"):
            response = decide(world, appeal_id, action, {"resolution_note": "ghi chu"}, token=token)
            assert response.status_code == 403 and error_code(response) == "INSUFFICIENT_SCOPE"
    assert world.registry.decisions == []
    assert world.registry.flags[flag_id].status == "approved"


@pytest.mark.parametrize("action", ["resolve", "reject"])
def test_decision_validation_and_preconditions(action: str) -> None:
    world, flag_id, appeal_id = appeal_world()
    for body in ({}, {"resolution_note": ""}, {"resolution_note": "x" * 1001}, {"resolution_note": "ok", "status": "x"}):
        response = decide(world, appeal_id, action, body)
        assert response.status_code == 422 and error_code(response) == "VALIDATION_ERROR"
    missing = decide(world, appeal_id, action, {"resolution_note": "ok"}, if_match=None)
    assert missing.status_code == 400 and error_code(missing) == "INVALID_REQUEST"
    stale = decide(world, appeal_id, action, {"resolution_note": "ok"}, if_match='"9"')
    assert stale.status_code == 409 and error_code(stale) == "STALE_RESOURCE"
    unknown = decide(world, uid(777), action, {"resolution_note": "ok"})
    assert unknown.status_code == 404 and error_code(unknown) == "RESOURCE_NOT_FOUND"
    assert decide(world, "bad-id", action, {"resolution_note": "ok"}).status_code == 422
    assert world.registry.flags[flag_id].status == "approved"
    assert world.registry.appeals[appeal_id].status == "open"


@pytest.mark.parametrize("action", ["resolve", "reject"])
def test_closed_appeal_cannot_be_decided_again(action: str) -> None:
    world, _, appeal_id = appeal_world()
    first = data_of(decide(world, appeal_id, "reject", {"resolution_note": "xong"}))
    again = decide(world, appeal_id, action, {"resolution_note": "lan nua"}, if_match=first["etag"])
    assert again.status_code == 409 and error_code(again) == "INVALID_CASE_STATE"


def test_resolve_when_flag_already_revoked_returns_flag_state() -> None:
    world, flag_id, appeal_id = appeal_world()
    world.registry.flags[flag_id] = replace(world.registry.flags[flag_id], status="revoked")
    data = data_of(decide(world, appeal_id, "resolve", {"resolution_note": "xong"}))
    assert data["appeal"]["status"] == "resolved"
    assert data["flag"]["status"] == "revoked"


def test_appeal_email_and_statement_are_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    world, _, appeal_id = appeal_world()
    world.registry.fail = None
    caplog.set_level(logging.DEBUG)
    client = build_client(world)
    client.get(URL, headers=bearer(APPEAL_TOKEN))
    decide(world, appeal_id, "resolve", {"resolution_note": "ghi chu noi bo"})
    world.registry.fail = RuntimeError(f"provider echoed {EMAIL}")
    client.get(URL, headers=bearer(APPEAL_TOKEN))
    assert EMAIL not in caplog.text
    assert "Tôi là chủ tài khoản" not in caplog.text
