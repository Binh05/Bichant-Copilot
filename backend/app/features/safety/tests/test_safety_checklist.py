import socket

import pytest

from app.features.safety.tests.support import API_PREFIX, assert_envelope

CHECKLIST_URL = f"{API_PREFIX}/emergency-checklist"
BASE_CODES = ["STOP_FURTHER_PAYMENT", "CONTACT_PROVIDER_NOW", "PRESERVE_EVIDENCE"]


def item_codes(body: dict) -> list[str]:
    return [item["code"] for item in body["data"]["items"]]


def test_checklist_without_scenario_returns_base_items_by_priority(client):
    response = client.get(CHECKLIST_URL)

    body = assert_envelope(response)
    assert response.status_code == 200
    assert body["success"] is True
    assert item_codes(body) == BASE_CODES
    priorities = [item["priority"] for item in body["data"]["items"]]
    assert priorities == sorted(priorities, reverse=True)
    assert set(body["data"]["items"][0]) == {"code", "priority", "title", "instructions"}


def test_scam_transfer_scenario_adds_credential_and_recovery_guidance(client):
    body = assert_envelope(client.get(CHECKLIST_URL, params={"scenario": "scam_transfer"}))

    codes = item_codes(body)
    assert set(BASE_CODES) <= set(codes)
    assert "PROTECT_ACCOUNT_ACCESS" in codes
    assert "REJECT_RECOVERY_OFFERS" in codes
    assert codes[0] == "STOP_FURTHER_PAYMENT"


def test_wrong_transfer_scenario_forbids_second_transfer(client):
    body = assert_envelope(client.get(CHECKLIST_URL, params={"scenario": "wrong_transfer"}))

    codes = item_codes(body)
    assert set(BASE_CODES) <= set(codes)
    assert codes[1] == "NO_SECOND_TRANSFER"
    entry = next(item for item in body["data"]["items"] if item["code"] == "NO_SECOND_TRANSFER")
    assert "tài khoản khác" in entry["title"]


@pytest.mark.parametrize("scenario", ["unknown", "", "SCAM_TRANSFER"])
def test_invalid_scenario_returns_validation_envelope(client, scenario):
    response = client.get(CHECKLIST_URL, params={"scenario": scenario})

    body = assert_envelope(response)
    assert response.status_code == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"][0]["field"] == "scenario"


def test_checklist_rejects_post_with_method_error_envelope(client):
    response = client.post(CHECKLIST_URL)

    body = assert_envelope(response)
    assert response.status_code == 405
    assert body["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_checklist_needs_no_database_network_or_ai(client, monkeypatch):
    def forbid_connection(*_args, **_kwargs):
        raise AssertionError("checklist attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", forbid_connection)
    monkeypatch.setattr(socket, "create_connection", forbid_connection)

    for scenario in (None, "scam_transfer", "wrong_transfer"):
        params = {"scenario": scenario} if scenario else None
        assert client.get(CHECKLIST_URL, params=params).status_code == 200
