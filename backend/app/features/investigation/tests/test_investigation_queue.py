from datetime import timedelta

from app.features.investigation.tests.fakes import START, World, build_world, uid
from app.features.investigation.tests.support import (
    bearer,
    build_client,
    collect_keys,
    data_of,
    error_code,
)

FORBIDDEN_KEYS = {
    "victim_profile",
    "full_name",
    "phone",
    "contact_email",
    "access_token",
    "access_token_hash",
    "raw_value",
    "content_text",
    "storage_key",
    "signed_url",
    "fingerprint",
    "account_number",
    "evidence",
}
FULL_ACCOUNT = "970412345678"
FULL_PHONE = "0912345678"


def queue(world: World, query: str = "") -> dict:
    client = build_client(world)
    response = client.get(f"/api/v1/console/cases{query}", headers=bearer())
    return data_of(response)


def ids(page: dict) -> list[str]:
    return [item["case_id"] for item in page["items"]]


def sorting_world() -> World:
    world = build_world()
    incident = START - timedelta(hours=2)
    world.casework.add_case(1, urgent_score=50, incident_at=incident + timedelta(minutes=30))
    world.casework.add_case(2, urgent_score=90, incident_at=incident)
    world.casework.add_case(3, urgent_score=50, incident_at=incident)
    world.casework.add_case(4, urgent_score=50, incident_at=None)
    world.casework.add_case(5, urgent_score=50, incident_at=incident, created_at=START - timedelta(days=1))
    world.casework.add_case(6, urgent_score=0)
    return world


def test_queue_uses_fixed_sort_order() -> None:
    page = queue(sorting_world())
    assert ids(page) == [str(uid(number)) for number in (2, 5, 3, 1, 4, 6)]
    assert page["next_cursor"] is None


def test_queue_puts_higher_urgent_score_first() -> None:
    world = build_world()
    world.casework.add_case(1, urgent_score=10)
    world.casework.add_case(2, urgent_score=95)
    world.casework.add_case(3, urgent_score=60)
    page = queue(world)
    assert [item["urgent_score"] for item in page["items"]] == [95, 60, 10]
    assert ids(page) == [str(uid(number)) for number in (2, 3, 1)]


def test_queue_item_matches_contract_and_never_computes_score() -> None:
    world = build_world()
    account = world.casework.add_entity(1, "VCB •••• 1234")
    phone = world.casework.add_entity(2, "09••••5678", "phone")
    case_id = world.casework.add_case(
        1,
        urgent_score=0,
        outgoing=6_700_000,
        incoming=260_000,
        links={account: ("recipient",), phone: ("contact",)},
    )
    page = queue(world)
    assert page["items"] == [
        {
            "case_id": str(case_id),
            "status": "ready",
            "urgent_score": 0,
            "incident_at": None,
            "loss_vnd": 6_440_000,
            "entity_count": 2,
            "masked_entities": ["VCB •••• 1234", "09••••5678"],
            "pending_risk_review": False,
        }
    ]
    assert isinstance(page["items"][0]["loss_vnd"], int)


def test_queue_clamps_stored_score_without_changing_the_store() -> None:
    world = build_world()
    world.casework.add_case(1, urgent_score=250)
    world.casework.add_case(2, urgent_score=-4)
    page = queue(world)
    assert [item["urgent_score"] for item in page["items"]] == [100, 0]
    assert world.casework.cases[uid(1)].dto.urgent_score == 250


def test_default_status_excludes_closed_and_filters_accept_repeat_and_commas() -> None:
    world = build_world()
    world.casework.add_case(1, status="confirmed")
    world.casework.add_case(2, status="ready")
    world.casework.add_case(3, status="closed")
    assert set(ids(queue(world))) == {str(uid(1)), str(uid(2))}
    assert ids(queue(world, "?status=closed")) == [str(uid(3))]
    assert set(ids(queue(world, "?status=confirmed&status=closed"))) == {str(uid(1)), str(uid(3))}
    assert set(ids(queue(world, "?status=ready,closed"))) == {str(uid(2)), str(uid(3))}
    assert ids(queue(world, "?status=needs_review")) == []


def test_min_urgent_score_filters_inclusively() -> None:
    world = build_world()
    world.casework.add_case(1, urgent_score=40)
    world.casework.add_case(2, urgent_score=41)
    world.casework.add_case(3, urgent_score=100)
    assert set(ids(queue(world, "?min_urgent_score=41"))) == {str(uid(2)), str(uid(3))}
    assert len(ids(queue(world, "?min_urgent_score=0"))) == 3
    assert ids(queue(world, "?min_urgent_score=100")) == [str(uid(3))]


def test_cursor_pages_without_gaps_or_duplicates() -> None:
    world = sorting_world()
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        suffix = f"?limit=2&cursor={cursor}" if cursor else "?limit=2"
        page = queue(world, suffix)
        seen.extend(ids(page))
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert pages == 3
    assert seen == ids(queue(world))
    assert len(set(seen)) == 6


def test_cursor_is_opaque_and_survives_new_cases_deterministically() -> None:
    world = sorting_world()
    first = queue(world, "?limit=2")
    assert "case_id" not in first["next_cursor"] and str(uid(2)) not in first["next_cursor"]
    world.casework.add_case(7, urgent_score=99)
    second = queue(world, f"?limit=2&cursor={first['next_cursor']}")
    assert ids(second) == [str(uid(3)), str(uid(1))]


def test_cursor_is_bound_to_its_filter_and_rejects_tampering() -> None:
    world = sorting_world()
    cursor = queue(world, "?limit=2")["next_cursor"]
    client = build_client(world)
    other_filter = client.get(f"/api/v1/console/cases?limit=2&min_urgent_score=10&cursor={cursor}", headers=bearer())
    assert other_filter.status_code == 400
    assert error_code(other_filter) == "INVALID_REQUEST"
    for broken in (cursor[:-3] + "abc", "garbage", cursor.split(".")[0], cursor + "."):
        response = client.get(f"/api/v1/console/cases?cursor={broken}", headers=bearer())
        assert response.status_code == 400, broken
        assert error_code(response) == "INVALID_REQUEST"
        assert response.json()["error"]["details"][0]["field"] == "cursor"


def test_cursor_signed_for_another_purpose_is_rejected() -> None:
    from app.core.security import sign_token

    forged = sign_token("console-flag-cursor", {"f": "x", "p": [1, 0, 0, 0, "a"]}, ttl_seconds=60)
    response = build_client(build_world()).get(f"/api/v1/console/cases?cursor={forged}", headers=bearer())
    assert response.status_code == 400
    assert error_code(response) == "INVALID_REQUEST"


def test_queue_parameter_validation_goes_through_global_pipeline() -> None:
    client = build_client(sorting_world())
    for query in (
        "?limit=0",
        "?limit=101",
        "?limit=abc",
        "?min_urgent_score=-1",
        "?min_urgent_score=101",
        "?min_urgent_score=x",
        "?status=" + "z" * 300,
    ):
        response = client.get(f"/api/v1/console/cases{query}", headers=bearer())
        assert response.status_code == 422, query
        assert error_code(response) == "VALIDATION_ERROR"
    for query in ("?status=deleted", "?status=ready,,closed", "?status=", "?status=READY"):
        response = client.get(f"/api/v1/console/cases{query}", headers=bearer())
        assert response.status_code == 422, query
        assert error_code(response) == "VALIDATION_ERROR"


def test_limit_defaults_to_25_and_accepts_100() -> None:
    world = build_world()
    for number in range(1, 131):
        world.casework.add_case(number, urgent_score=number % 100)
    assert len(queue(world)["items"]) == 25
    page = queue(world, "?limit=100")
    assert len(page["items"]) == 100
    assert page["next_cursor"] is not None
    assert world.casework.page_calls >= 4


def test_pending_risk_review_is_derived_from_pending_flags_only() -> None:
    world = build_world()
    pending_entity = world.casework.add_entity(1, "VCB •••• 1234")
    approved_entity = world.casework.add_entity(2, "ACB •••• 9999")
    pending_case = world.casework.add_case(1, urgent_score=3, links={pending_entity: ("recipient",)})
    approved_case = world.casework.add_case(2, urgent_score=2, links={approved_entity: ("recipient",)})
    plain_case = world.casework.add_case(3, urgent_score=1)
    world.registry.seed_flag(pending_entity, status="pending")
    world.registry.seed_flag(approved_entity, status="approved")
    page = queue(world)
    flagged = {item["case_id"]: item["pending_risk_review"] for item in page["items"]}
    assert flagged == {str(pending_case): True, str(approved_case): False, str(plain_case): False}
    assert {call[0] for call in world.registry.list_calls} == {"pending"}


def test_queue_never_exposes_pii_or_raw_evidence_fields() -> None:
    world = build_world()
    account = world.casework.add_entity(1, "VCB •••• 1234")
    world.casework.add_case(1, links={account: ("recipient",)})
    client = build_client(world)
    response = client.get("/api/v1/console/cases", headers=bearer())
    body = response.json()
    assert not collect_keys(body) & FORBIDDEN_KEYS
    assert FULL_ACCOUNT not in response.text and FULL_PHONE not in response.text
    assert set(body["data"]["items"][0]) == {
        "case_id",
        "status",
        "urgent_score",
        "incident_at",
        "loss_vnd",
        "entity_count",
        "masked_entities",
        "pending_risk_review",
    }


def test_empty_queue_is_a_normal_envelope() -> None:
    page = queue(build_world())
    assert page == {"items": [], "next_cursor": None}


def test_queue_scan_does_not_mutate_scores() -> None:
    world = sorting_world()
    before = {case_id: record.dto.urgent_score for case_id, record in world.casework.cases.items()}
    queue(world)
    queue(world, "?min_urgent_score=60")
    assert {case_id: record.dto.urgent_score for case_id, record in world.casework.cases.items()} == before
