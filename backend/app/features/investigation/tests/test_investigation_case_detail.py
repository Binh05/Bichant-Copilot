from dataclasses import fields

from app.features.casework.api import ConfirmedCaseDto
from app.features.investigation.contracts import CaseDetailDto
from app.features.investigation.tests.fakes import START, build_world, uid
from app.features.investigation.tests.support import (
    bearer,
    build_client,
    collect_keys,
    data_of,
    error_code,
)
from app.features.investigation.web.schemas.case_detail import CaseDetailSchema

FORBIDDEN_KEYS = {
    "victim_profile",
    "full_name",
    "phone",
    "address",
    "contact_email",
    "access_token",
    "access_token_hash",
    "raw_value",
    "confirmed_value",
    "content_text",
    "storage_key",
    "signed_url",
    "url",
    "fingerprint",
    "account_number",
    "documents",
    "evidence",
    "message",
}


def seeded():
    world = build_world()
    account = world.casework.add_entity(1, "VCB •••• 1234")
    phone = world.casework.add_entity(2, "09••••5678", "phone")
    case_id = world.casework.add_case(
        1,
        urgent_score=0,
        outgoing=6_700_000,
        incoming=260_000,
        links={account: ("recipient",), phone: ("contact", "sender")},
    )
    return world, case_id, account, phone


def test_detail_exposes_confirmed_summary_timeline_progress_and_masked_entities() -> None:
    world, case_id, _, phone = seeded()
    response = build_client(world).get(f"/api/v1/console/cases/{case_id}", headers=bearer())
    detail = data_of(response)
    assert detail["case_id"] == str(case_id)
    assert detail["status"] == "ready"
    assert detail["totals"] == {
        "total_outgoing_vnd": 6_700_000,
        "total_incoming_vnd": 260_000,
        "loss_vnd": 6_440_000,
        "currency": "VND",
    }
    assert [item["direction"] for item in detail["timeline"]] == ["outgoing", "incoming"]
    assert detail["timeline"][0]["amount_vnd"] == 6_700_000
    assert detail["action_progress"] == {"total": 3, "pending": 1, "done": 1, "skipped": 1}
    assert {item["masked_value"] for item in detail["entities"]} == {"VCB •••• 1234", "09••••5678"}
    assert next(item for item in detail["entities"] if item["entity_id"] == str(phone))["roles"] == [
        "contact",
        "sender",
    ]
    assert detail["incident_at"] is None
    assert detail["created_at"] == (START.replace(minute=1)).isoformat().replace("+00:00", "Z")


def test_detail_returns_score_version_from_casework() -> None:
    world, case_id, _, _ = seeded()
    detail = data_of(build_client(world).get(f"/api/v1/console/cases/{case_id}", headers=bearer()))
    assert detail["score_version"] == "hackathon-v1"
    assert detail["urgent_score"] == 0


def test_detail_passes_through_whatever_version_casework_reports() -> None:
    world = build_world()
    case_id = world.casework.add_case(7, urgent_score=88, score_version="hackathon-v2")
    detail = data_of(build_client(world).get(f"/api/v1/console/cases/{case_id}", headers=bearer()))
    assert detail["score_version"] == "hackathon-v2"
    assert detail["urgent_score"] == 88


def test_detail_never_returns_victim_data_evidence_tokens_or_urls() -> None:
    world, case_id, _, _ = seeded()
    response = build_client(world).get(f"/api/v1/console/cases/{case_id}", headers=bearer())
    assert not collect_keys(response.json()) & FORBIDDEN_KEYS
    assert "970412345678" not in response.text and "0912345678" not in response.text
    assert "http" not in response.text.lower()
    assert response.headers["Cache-Control"] == "no-store"


def test_console_drops_incident_summary_even_when_the_source_dto_carries_it() -> None:
    names = {item.name for item in fields(ConfirmedCaseDto)}
    assert "incident_summary" in names
    assert "incident_summary" not in {item.name for item in fields(CaseDetailDto)}
    assert "incident_summary" not in CaseDetailSchema.model_fields
    world, case_id, _, _ = seeded()
    world.casework.set_summary(case_id, "Nguyen Van A, 0912345678 da chuyen tien.")
    response = build_client(world).get(f"/api/v1/console/cases/{case_id}", headers=bearer())
    assert response.status_code == 200
    assert "incident_summary" not in response.json()["data"]
    assert "incident_summary" not in collect_keys(response.json())
    assert "Nguyen Van A" not in response.text and "0912345678" not in response.text


def test_detail_has_no_victim_free_text_or_raw_fields() -> None:
    names = {item.name for item in fields(ConfirmedCaseDto)}
    assert not {name for name in names if "raw" in name or "victim" in name or "ocr" in name or "unconfirmed" in name}
    world, case_id, _, _ = seeded()
    response = build_client(world).get(f"/api/v1/console/cases/{case_id}", headers=bearer())
    assert not collect_keys(response.json()) & FORBIDDEN_KEYS


def test_unknown_or_unconfirmed_case_is_not_found() -> None:
    world, _, _, _ = seeded()
    client = build_client(world)
    response = client.get(f"/api/v1/console/cases/{uid(999)}", headers=bearer())
    assert response.status_code == 404
    assert error_code(response) == "CASE_NOT_FOUND"


def test_malformed_case_id_is_a_validation_error() -> None:
    response = build_client(build_world()).get("/api/v1/console/cases/not-a-uuid", headers=bearer())
    assert response.status_code == 422
    assert error_code(response) == "VALIDATION_ERROR"
