import asyncio
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

from app.features.investigation.application.mapping import to_component
from app.features.investigation.infrastructure import casework_gateway
from app.features.investigation.tests.fakes import START, World, build_world, uid
from app.features.investigation.tests.support import (
    COMPONENT,
    CONSOLE_TOKEN,
    RISK_TOKEN,
    assert_envelope,
    bearer,
    build_client,
    collect_keys,
    data_of,
    error_code,
)
from app.features.investigation.web.schemas.risk_flags import CreateRiskFlagRequest

URL = "/api/v1/console/risk-flags"


def shared_world() -> tuple[World, dict[str, object]]:
    world = build_world()
    shared = world.casework.add_entity(1, "VCB •••• 1234")
    first = world.casework.add_case(1, links={shared: ("recipient",)})
    second = world.casework.add_case(2, links={shared: ("recipient",)})
    return world, {"entity": shared, "a": first, "b": second}


def current_version(world: World, case_id) -> str:
    client = build_client(world)
    return data_of(client.get(f"/api/v1/console/cases/{case_id}/component", headers=bearer()))["component_version"]


def create(world: World, ref: dict[str, object], *, version: str | None = None, key: str = "idem-key-0001", **overrides):
    body = {
        "entity_id": str(ref["entity"]),
        "risk_level": "high",
        "reason_codes": ["MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"],
        "expires_at": (START + timedelta(days=30)).isoformat(),
        "component_version": version or current_version(world, ref["a"]),
        **overrides,
    }
    headers = {**bearer(RISK_TOKEN)}
    if key:
        headers["Idempotency-Key"] = key
    return build_client(world).post(URL, json=body, headers=headers)


def decide(world: World, flag_id, action: str, body: dict, *, if_match: str | None = '"1"'):
    headers = {**bearer(RISK_TOKEN)}
    if if_match is not None:
        headers["If-Match"] = if_match
    return build_client(world).post(f"{URL}/{flag_id}/{action}", json=body, headers=headers)


def test_create_recomputes_component_and_passes_both_versions() -> None:
    world, ref = shared_world()
    version = current_version(world, ref["a"])
    response = create(world, ref, version=version)
    assert response.status_code == 201
    data = data_of(response)
    assert data["status"] == "pending" and data["supporting_case_count"] == 2
    assert data["masked_value"] == "VCB •••• 1234" and data["entity_type"] == "bank_account"
    assert response.headers["ETag"] == data["etag"] == '"1"'
    command = world.registry.create_commands[0]
    assert command.component_version == version == command.current_component_version
    assert command.requested_by == "staff-risk"
    assert command.entity_id == ref["entity"]


def test_create_body_is_exactly_the_documented_contract() -> None:
    world, ref = shared_world()
    body = {
        "entity_id": str(ref["entity"]),
        "risk_level": "high",
        "reason_codes": ["MULTIPLE_REPORTS"],
        "component_version": current_version(world, ref["a"]),
    }
    headers = {**bearer(RISK_TOKEN), "Idempotency-Key": "idem-key-0001"}
    response = build_client(world).post(URL, json=body, headers=headers)
    assert response.status_code == 201
    assert data_of(response)["entity_id"] == str(ref["entity"])
    assert world.registry.create_commands[0].expires_at is None


def test_create_rejects_case_id_as_an_extra_field() -> None:
    world, ref = shared_world()
    response = create(world, ref, case_id=str(ref["a"]))
    assert response.status_code == 422
    assert error_code(response) == "VALIDATION_ERROR"
    assert world.registry.create_commands == []
    assert world.registry.flags == {}


def test_create_request_schema_fields_and_extra_policy() -> None:
    assert set(CreateRiskFlagRequest.model_fields) == {
        "entity_id",
        "risk_level",
        "reason_codes",
        "expires_at",
        "component_version",
    }
    assert CreateRiskFlagRequest.model_config["extra"] == "forbid"


def test_create_idempotency_scope_uses_staff_principal_method_and_path() -> None:
    world, ref = shared_world()
    create(world, ref, key="idem-key-7777")
    scope = world.registry.create_idempotency[0]
    assert (scope.key, scope.principal, scope.method, scope.path) == (
        "idem-key-7777",
        "staff-risk",
        "POST",
        "/api/v1/console/risk-flags",
    )


def test_create_replay_returns_same_flag_and_reuse_with_other_body_conflicts() -> None:
    world, ref = shared_world()
    version = current_version(world, ref["a"])
    first = create(world, ref, version=version)
    again = create(world, ref, version=version)
    assert data_of(again)["flag_id"] == data_of(first)["flag_id"]
    assert len(world.registry.flags) == 1
    conflicting = create(world, ref, version=version, risk_level="medium")
    assert conflicting.status_code == 409
    assert error_code(conflicting) == "IDEMPOTENCY_KEY_REUSED"


def test_create_requires_a_valid_idempotency_key() -> None:
    world, ref = shared_world()
    missing = create(world, ref, key="")
    assert missing.status_code == 400 and error_code(missing) == "INVALID_REQUEST"
    malformed = create(world, ref, key="short")
    assert malformed.status_code == 400 and error_code(malformed) == "INVALID_REQUEST"
    assert world.registry.create_commands == []


def test_create_with_stale_component_version_is_rejected_by_registry_with_both_versions() -> None:
    world, ref = shared_world()
    stale = current_version(world, ref["a"])
    world.casework.set_loss(ref["a"], 5)
    response = create(world, ref, version=stale)
    assert response.status_code == 409
    assert error_code(response) == "STALE_COMPONENT"
    command = world.registry.create_commands[0]
    assert command.component_version == stale != command.current_component_version
    assert world.registry.flags == {}


def test_create_with_version_of_a_different_component_is_stale() -> None:
    world, ref = shared_world()
    outsider = world.casework.add_entity(9, "ACB •••• 0000")
    other_case = world.casework.add_case(9, links={outsider: ("recipient",)})
    response = create(world, ref, entity_id=str(outsider))
    assert response.status_code == 409
    assert error_code(response) == "STALE_COMPONENT"
    command = world.registry.create_commands[0]
    assert command.current_component_version == current_version(world, other_case) != command.component_version


def test_create_for_unknown_entity_is_resource_not_found_without_pii() -> None:
    world, ref = shared_world()
    response = create(world, ref, version=COMPONENT, entity_id=str(uid(404)))
    assert response.status_code == 404
    assert error_code(response) == "RESOURCE_NOT_FOUND"
    assert str(uid(404)) not in response.text
    assert world.registry.create_commands == []


def test_create_for_entity_without_supporting_cases_is_resource_not_found() -> None:
    world, ref = shared_world()
    orphan = world.casework.add_entity(7, "ZZZ •••• 0007")
    response = create(world, ref, version=COMPONENT, entity_id=str(orphan))
    assert response.status_code == 404
    assert error_code(response) == "RESOURCE_NOT_FOUND"
    assert "ZZZ" not in response.text
    assert world.registry.create_commands == []


def test_component_version_agrees_between_case_views_and_entity_lookup() -> None:
    world, ref = shared_world()
    third = world.casework.add_case(3, links={ref["entity"]: ("recipient",)})
    versions = {current_version(world, case_id) for case_id in (ref["a"], ref["b"], third)}
    assert len(versions) == 1
    response = create(world, ref, version=next(iter(versions)))
    assert response.status_code == 201
    command = world.registry.create_commands[0]
    assert command.component_version == command.current_component_version


def test_component_version_does_not_depend_on_anchor_case() -> None:
    world, ref = shared_world()
    graph_a = asyncio.run(world.casework.confirmed_graph(ref["a"]))
    graph_b = asyncio.run(world.casework.confirmed_graph(ref["b"]))
    by_entity = asyncio.run(world.casework.confirmed_graph_for_entity(ref["entity"]))
    assert graph_a.anchor_case_id != graph_b.anchor_case_id
    variants = (graph_a, graph_b, by_entity, replace(graph_a, anchor_case_id=uid(12345)))
    assert len({to_component(graph, START).component_version for graph in variants}) == 1


def test_gateway_delegates_entity_lookup_to_the_casework_public_api(monkeypatch) -> None:
    calls: list[UUID] = []
    sentinel = object()

    async def fake_lookup(entity_id: UUID) -> object:
        calls.append(entity_id)
        return sentinel

    monkeypatch.setattr(casework_gateway, "get_confirmed_graph_for_entity", fake_lookup)
    assert asyncio.run(casework_gateway.CaseworkGateway().confirmed_graph_for_entity(uid(77))) is sentinel
    assert calls == [uid(77)]


def test_create_rejects_client_supplied_support_status_and_reviewer_fields() -> None:
    world, ref = shared_world()
    for extra in (
        {"supporting_case_count": 99},
        {"status": "approved"},
        {"approved_by": "someone-else"},
        {"requested_by": "someone-else"},
        {"current_component_version": COMPONENT},
    ):
        response = create(world, ref, **extra)
        assert response.status_code == 422, extra
        assert error_code(response) == "VALIDATION_ERROR"
    assert world.registry.create_commands == []


def test_supporting_count_always_comes_from_casework_not_the_request() -> None:
    world, ref = shared_world()
    data = data_of(create(world, ref))
    assert data["supporting_case_count"] == 2
    world.casework.add_case(3, links={ref["entity"]: ("recipient",)})
    approved = data_of(decide(world, data["flag_id"], "approve", {}))
    assert approved["supporting_case_count"] == 3


def test_create_validation_errors_are_422_envelopes() -> None:
    world, ref = shared_world()
    for overrides in (
        {"risk_level": "critical"},
        {"reason_codes": []},
        {"reason_codes": ["x" * 100]},
        {"reason_codes": ["A"] * 11},
        {"component_version": ""},
        {"component_version": "x" * 200},
        {"entity_id": "nope"},
        {"expires_at": "yesterday"},
    ):
        response = create(world, ref, **overrides)
        assert response.status_code == 422, overrides
        assert error_code(response) == "VALIDATION_ERROR"


def test_duplicate_active_flag_is_a_conflict() -> None:
    world, ref = shared_world()
    assert create(world, ref).status_code == 201
    second = create(world, ref, key="idem-key-0002")
    assert second.status_code == 409
    assert error_code(second) == "ACTIVE_RISK_FLAG_EXISTS"


def test_approve_uses_principal_as_reviewer_and_returns_new_etag() -> None:
    world, ref = shared_world()
    flag = data_of(create(world, ref))
    response = decide(world, flag["flag_id"], "approve", {"review_note": "Đã đối chiếu hai vụ."})
    data = data_of(response)
    assert data["status"] == "approved"
    assert data["approved_by"] == "staff-risk" and data["reviewed_by"] == "staff-risk"
    assert data["review_note"] == "Đã đối chiếu hai vụ."
    assert response.headers["ETag"] == data["etag"] == '"2"'
    command = world.registry.decisions[-1]
    assert command.reviewer == "staff-risk" and command.if_match == '"1"'


def test_client_cannot_choose_the_reviewer() -> None:
    world, ref = shared_world()
    flag = data_of(create(world, ref))
    for body in ({"reviewer": "boss"}, {"approved_by": "boss"}, {"review_note": "ok", "status": "approved"}):
        response = decide(world, flag["flag_id"], "approve", body)
        assert response.status_code == 422
    assert world.registry.decisions == []


def test_approve_review_note_length_is_validated() -> None:
    world, ref = shared_world()
    flag = data_of(create(world, ref))
    response = decide(world, flag["flag_id"], "approve", {"review_note": "x" * 1001})
    assert response.status_code == 422 and error_code(response) == "VALIDATION_ERROR"
    assert data_of(decide(world, flag["flag_id"], "approve", {"review_note": "x" * 1000}))["status"] == "approved"


def test_if_match_is_required_and_stale_versions_conflict() -> None:
    world, ref = shared_world()
    flag = data_of(create(world, ref))
    for action, body in (("approve", {}), ("reject", {"reason": "khong du"}), ("revoke", {"reason": "khong du"})):
        missing = decide(world, flag["flag_id"], action, body, if_match=None)
        assert missing.status_code == 400 and error_code(missing) == "INVALID_REQUEST"
        blank = decide(world, flag["flag_id"], action, body, if_match="  ")
        assert blank.status_code == 400
    assert world.registry.decisions == []
    stale = decide(world, flag["flag_id"], "approve", {}, if_match='"7"')
    assert stale.status_code == 409 and error_code(stale) == "STALE_RESOURCE"
    assert world.registry.flags[UUID(flag["flag_id"])].status == "pending"


def test_reject_requires_reason_and_only_applies_to_pending() -> None:
    world, ref = shared_world()
    flag = data_of(create(world, ref))
    for body in ({}, {"reason": ""}, {"reason": "x" * 1001}, {"reason": "ok", "extra": 1}):
        assert decide(world, flag["flag_id"], "reject", body).status_code == 422
    rejected = data_of(decide(world, flag["flag_id"], "reject", {"reason": "Không đủ căn cứ."}))
    assert rejected["status"] == "rejected" and rejected["review_note"] == "Không đủ căn cứ."
    assert rejected["reviewed_by"] == "staff-risk"
    again = decide(world, flag["flag_id"], "reject", {"reason": "lan nua"}, if_match=rejected["etag"])
    assert again.status_code == 409 and error_code(again) == "INVALID_CASE_STATE"


def test_revoke_only_applies_to_approved_and_removes_public_state() -> None:
    world, ref = shared_world()
    flag = data_of(create(world, ref))
    premature = decide(world, flag["flag_id"], "revoke", {"reason": "qua som"})
    assert premature.status_code == 409 and error_code(premature) == "INVALID_CASE_STATE"
    approved = data_of(decide(world, flag["flag_id"], "approve", {}))
    for body in ({}, {"reason": ""}):
        assert decide(world, flag["flag_id"], "revoke", body, if_match=approved["etag"]).status_code == 422
    revoked = data_of(decide(world, flag["flag_id"], "revoke", {"reason": "Thông tin thay đổi."}, if_match=approved["etag"]))
    assert revoked["status"] == "revoked" and revoked["review_note"] == "Thông tin thay đổi."
    assert world.registry.flags[UUID(flag["flag_id"])].status == "revoked"


def test_approved_flag_cannot_be_approved_or_rejected_again() -> None:
    world, ref = shared_world()
    flag = data_of(create(world, ref))
    approved = data_of(decide(world, flag["flag_id"], "approve", {}))
    for action, body in (("approve", {}), ("reject", {"reason": "doi y"})):
        response = decide(world, flag["flag_id"], action, body, if_match=approved["etag"])
        assert response.status_code == 409 and error_code(response) == "INVALID_CASE_STATE"


def test_decision_on_unknown_flag_is_not_found() -> None:
    world, _ = shared_world()
    response = decide(world, uid(555), "approve", {})
    assert response.status_code == 404 and error_code(response) == "RESOURCE_NOT_FOUND"
    assert decide(world, "bad-id", "approve", {}).status_code == 422


def test_list_flags_masks_entities_and_exposes_no_fingerprints() -> None:
    world, ref = shared_world()
    world.registry.seed_flag(ref["entity"], status="approved")
    orphan = world.casework.add_entity(8, "ZZZ •••• 0001")
    world.registry.seed_flag(orphan, status="revoked", age_minutes=1)
    client = build_client(world)
    response = client.get(URL, headers=bearer(RISK_TOKEN))
    items = data_of(response)["items"]
    assert [item["masked_value"] for item in items] == ["VCB •••• 1234", None]
    assert items[1]["entity_type"] is None
    for key in ("fingerprint", "account_number", "phone", "access_token"):
        assert key not in collect_keys(response.json())
    assert "970412345678" not in response.text
    assert {"flag_id", "entity_id", "status", "supporting_case_count", "reviewed_by", "created_at", "updated_at"} <= set(items[0])


def test_list_flags_filters_paginates_and_validates() -> None:
    world, ref = shared_world()
    for index in range(5):
        world.registry.seed_flag(ref["entity"], status="approved" if index % 2 == 0 else "pending", age_minutes=index)
    client = build_client(world)
    approved = data_of(client.get(f"{URL}?status=approved", headers=bearer(RISK_TOKEN)))
    assert len(approved["items"]) == 3 and {item["status"] for item in approved["items"]} == {"approved"}
    seen: list[str] = []
    cursor = None
    while True:
        suffix = f"?limit=2&cursor={cursor}" if cursor else "?limit=2"
        page = data_of(client.get(f"{URL}{suffix}", headers=bearer(RISK_TOKEN)))
        seen.extend(item["flag_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 5
    page = data_of(client.get(f"{URL}?limit=2", headers=bearer(RISK_TOKEN)))
    mismatched = client.get(f"{URL}?status=pending&limit=2&cursor={page['next_cursor']}", headers=bearer(RISK_TOKEN))
    assert mismatched.status_code == 400 and error_code(mismatched) == "INVALID_REQUEST"
    for query in ("?limit=0", "?limit=101", "?limit=x", "?status=" + "x" * 40):
        assert client.get(f"{URL}{query}", headers=bearer(RISK_TOKEN)).status_code == 422
    bad_status = client.get(f"{URL}?status=bogus", headers=bearer(RISK_TOKEN))
    assert bad_status.status_code == 422 and error_code(bad_status) == "VALIDATION_ERROR"


def test_console_scope_cannot_mutate_or_list_flags() -> None:
    world, ref = shared_world()
    flag = world.registry.seed_flag(ref["entity"])
    client = build_client(world)
    listing = client.get(URL, headers=bearer(CONSOLE_TOKEN))
    assert listing.status_code == 403
    mutation = client.post(f"{URL}/{flag.flag_id}/approve", json={}, headers={**bearer(CONSOLE_TOKEN), "If-Match": '"1"'})
    assert mutation.status_code == 403
    assert world.registry.decisions == []


def test_flag_responses_are_enveloped_with_no_store() -> None:
    world, ref = shared_world()
    response = create(world, ref)
    assert_envelope(response)
    assert response.headers["Cache-Control"] == "no-store"
