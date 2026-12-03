import re

from app.features.investigation.tests.fakes import World, build_world, uid
from app.features.investigation.tests.support import (
    bearer,
    build_client,
    data_of,
    error_code,
)

VERSION_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")


def shared_world() -> tuple[World, dict[str, object]]:
    world = build_world()
    shared = world.casework.add_entity(1, "VCB •••• 1234")
    other = world.casework.add_entity(2, "ACB •••• 9999")
    solo = world.casework.add_entity(3, "09••••5678", "phone")
    first = world.casework.add_case(1, outgoing=6_700_000, incoming=260_000, links={shared: ("recipient",)})
    second = world.casework.add_case(2, outgoing=2_000_000, links={shared: ("recipient",), solo: ("contact",)})
    third = world.casework.add_case(3, outgoing=4_000_000, links={other: ("recipient",)})
    return world, {"shared": shared, "other": other, "solo": solo, "a": first, "b": second, "c": third}


def component(world: World, case_id) -> dict:
    return data_of(build_client(world).get(f"/api/v1/console/cases/{case_id}/component", headers=bearer()))


def brief(world: World, case_id, version: str):
    return build_client(world).post(
        f"/api/v1/console/cases/{case_id}/component/brief",
        json={"component_version": version},
        headers=bearer(),
    )


def test_cases_sharing_an_identity_are_connected_and_distinct_cases_are_not() -> None:
    world, ref = shared_world()
    joined = component(world, ref["a"])
    assert {item["case_id"] for item in joined["cases"]} == {str(ref["a"]), str(ref["b"])}
    assert joined["case_count"] == 2 and joined["entity_count"] == 2
    assert {item["entity_id"] for item in joined["entities"]} == {str(ref["shared"]), str(ref["solo"])}
    isolated = component(world, ref["c"])
    assert [item["case_id"] for item in isolated["cases"]] == [str(ref["c"])]
    assert isolated["case_count"] == 1 and isolated["entity_count"] == 1
    assert {item["case_id"] for item in joined["cases"]}.isdisjoint({item["case_id"] for item in isolated["cases"]})


def test_component_matches_contract_shape_and_support_counts() -> None:
    world, ref = shared_world()
    data = component(world, ref["b"])
    assert set(data) == {
        "anchor_case_id",
        "computed_at",
        "component_version",
        "case_count",
        "entity_count",
        "cases",
        "entities",
        "edges",
    }
    assert data["anchor_case_id"] == str(ref["b"])
    assert VERSION_PATTERN.fullmatch(data["component_version"])
    shared = next(item for item in data["entities"] if item["entity_id"] == str(ref["shared"]))
    assert shared == {
        "entity_id": str(ref["shared"]),
        "entity_type": "bank_account",
        "masked_value": "VCB •••• 1234",
        "supporting_case_count": 2,
        "roles": ["recipient"],
    }
    assert {tuple(sorted(edge.items())) for edge in data["edges"]} == {
        (("case_id", str(ref["a"])), ("entity_id", str(ref["shared"])), ("role", "recipient")),
        (("case_id", str(ref["b"])), ("entity_id", str(ref["shared"])), ("role", "recipient")),
        (("case_id", str(ref["b"])), ("entity_id", str(ref["solo"])), ("role", "contact")),
    }
    losses = {item["case_id"]: item["loss_vnd"] for item in data["cases"]}
    assert losses == {str(ref["a"]): 6_440_000, str(ref["b"]): 2_000_000}


def test_component_version_is_deterministic_across_anchors_calls_and_input_order() -> None:
    world, ref = shared_world()
    from_a = component(world, ref["a"])
    from_b = component(world, ref["b"])
    assert from_a["component_version"] == from_b["component_version"]
    assert component(world, ref["a"])["component_version"] == from_a["component_version"]
    assert from_a["cases"] == sorted(from_a["cases"], key=lambda item: item["case_id"])
    assert from_a["entities"] == sorted(from_a["entities"], key=lambda item: item["entity_id"])
    assert from_a["edges"] == sorted(from_a["edges"], key=lambda item: (item["case_id"], item["entity_id"], item["role"]))


def test_component_version_changes_when_graph_loss_or_roles_change() -> None:
    world, ref = shared_world()
    baseline = component(world, ref["a"])["component_version"]
    world.casework.set_loss(ref["a"], 1_234_567)
    after_loss = component(world, ref["a"])["component_version"]
    assert after_loss != baseline
    world.casework.link(ref["c"], ref["shared"], "recipient")
    after_link = component(world, ref["a"])
    assert after_link["component_version"] not in {baseline, after_loss}
    assert after_link["case_count"] == 3


def test_missing_anchor_case_is_case_not_found() -> None:
    world, _ = shared_world()
    client = build_client(world)
    response = client.get(f"/api/v1/console/cases/{uid(404)}/component", headers=bearer())
    assert response.status_code == 404
    assert error_code(response) == "CASE_NOT_FOUND"
    missing_brief = brief(world, uid(404), "sha256:" + "0" * 64)
    assert missing_brief.status_code == 404
    assert error_code(missing_brief) == "CASE_NOT_FOUND"


def test_brief_facts_come_from_code_and_match_the_component() -> None:
    world, ref = shared_world()
    current = component(world, ref["a"])
    data = data_of(brief(world, ref["a"], current["component_version"]))
    assert data["facts"] == {
        "case_count": 2,
        "total_confirmed_loss_vnd": 8_440_000,
        "common_entity_count": 1,
    }
    assert data["component_version"] == current["component_version"]
    assert data["requires_staff_review"] is True
    assert set(data) == {
        "component_version",
        "facts",
        "summary",
        "coordination_draft",
        "requires_staff_review",
        "paragraphs",
        "requests",
        "drafted_by",
    }
    assert data["drafted_by"] == "template" and data["paragraphs"] == [data["summary"]]
    assert isinstance(data["facts"]["total_confirmed_loss_vnd"], int)


def test_brief_text_contains_no_number_outside_the_computed_facts() -> None:
    world, ref = shared_world()
    current = component(world, ref["a"])
    data = data_of(brief(world, ref["a"], current["component_version"]))
    allowed = {"2", "1", "8.440.000"}
    for text in (data["summary"], data["coordination_draft"]):
        assert set(re.findall(r"\d[\d.]*", text)) <= allowed
    assert "8.440.000" in data["summary"]
    for forbidden in ("1234", "VCB", "@", "http"):
        assert forbidden not in data["summary"] + data["coordination_draft"]


def test_brief_for_single_case_does_not_claim_shared_identity() -> None:
    world, ref = shared_world()
    current = component(world, ref["c"])
    data = data_of(brief(world, ref["c"], current["component_version"]))
    assert data["facts"]["common_entity_count"] == 0
    assert "chưa có định danh" in data["summary"]


def test_stale_component_version_is_rejected_without_a_brief() -> None:
    world, ref = shared_world()
    stale = component(world, ref["a"])["component_version"]
    world.casework.set_loss(ref["a"], 99)
    response = brief(world, ref["a"], stale)
    assert response.status_code == 409
    assert error_code(response) == "STALE_COMPONENT"
    assert response.json()["data"] is None


def test_client_supplied_version_is_never_trusted() -> None:
    world, ref = shared_world()
    response = brief(world, ref["a"], "sha256:" + "0" * 64)
    assert response.status_code == 409
    assert error_code(response) == "STALE_COMPONENT"


def test_brief_request_validation() -> None:
    world, ref = shared_world()
    client = build_client(world)
    url = f"/api/v1/console/cases/{ref['a']}/component/brief"
    for body in ({}, {"component_version": ""}, {"component_version": "x" * 200}, {"component_version": "a", "extra": 1}):
        response = client.post(url, json=body, headers=bearer())
        assert response.status_code == 422, body
        assert error_code(response) == "VALIDATION_ERROR"


def test_component_and_brief_never_contain_victim_data() -> None:
    world, ref = shared_world()
    client = build_client(world)
    response = client.get(f"/api/v1/console/cases/{ref['a']}/component", headers=bearer())
    version = response.json()["data"]["component_version"]
    text = response.text + brief(world, ref["a"], version).text
    for forbidden in ("full_name", "phone_number", "victim", "access_token", "storage_key", "970412345678"):
        assert forbidden not in text
    assert "recipient_case_count" not in text


def test_brief_is_not_sent_anywhere_and_only_reads_graph() -> None:
    world, ref = shared_world()
    current = component(world, ref["a"])
    brief(world, ref["a"], current["component_version"])
    assert world.registry.create_commands == [] and world.registry.decisions == []
