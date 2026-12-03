import socket

import pytest
from giovang_agent.checker import MISTAKEN_TRANSFER_GUIDANCE

from app.features.safety.tests.support import API_PREFIX, SOURCE_KEYS, assert_envelope

CHECKLIST_URL = f"{API_PREFIX}/emergency-checklist"
BASE_CODES = ["stop_transfers", "call_bank_hotline", "keep_evidence", "report_police"]
WRONG_TRANSFER_CODES = [f"WRONG_TRANSFER_{number}" for number in range(1, 5)]
ITEM_KEYS = {"code", "priority", "title", "instructions", "sources"}


def checklist_items(client, scenario: str | None = None) -> list[dict]:
    params = {"scenario": scenario} if scenario else None
    response = client.get(CHECKLIST_URL, params=params)
    body = assert_envelope(response)
    assert response.status_code == 200
    assert body["success"] is True
    return body["data"]["items"]


def assert_every_item_has_a_web_source(items: list[dict]) -> None:
    for item in items:
        assert item["sources"], item["code"]
        assert all(set(source) == SOURCE_KEYS for source in item["sources"])
        assert any(source["url"].startswith("https://") for source in item["sources"]), item["code"]


@pytest.mark.parametrize("scenario", [None, "scam_transfer"])
def test_checklist_returns_the_four_required_steps_with_sources(client, scenario):
    items = checklist_items(client, scenario)

    assert [item["code"] for item in items] == BASE_CODES
    assert [item["priority"] for item in items] == [100, 99, 98, 97]
    assert all(set(item) == ITEM_KEYS for item in items)
    assert all(item["title"] and item["instructions"] for item in items)
    assert_every_item_has_a_web_source(items)


def test_checklist_titles_name_the_steps_in_vietnamese(client):
    titles = [item["title"] for item in checklist_items(client)]

    assert titles[0] == "Không chuyển thêm bất kỳ khoản nào"
    assert titles[1] == "Gọi tổng đài ngân hàng của bạn"
    assert "công an" in titles[3]


def test_wrong_transfer_scenario_returns_the_four_fixed_steps(client):
    items = checklist_items(client, "wrong_transfer")

    assert [item["code"] for item in items] == WRONG_TRANSFER_CODES
    assert [item["priority"] for item in items] == [99, 98, 97, 96]
    assert [item["title"] for item in items] == list(MISTAKEN_TRANSFER_GUIDANCE)
    assert all(item["instructions"] == "" for item in items)
    assert_every_item_has_a_web_source(items)
    labels = {source["label"] for source in items[0]["sources"]}
    assert "Công an TP Hà Nội" in labels
    assert "Cục Cảnh sát hình sự" in labels


def test_wrong_transfer_steps_never_advise_a_second_transfer(client):
    titles = [item["title"] for item in checklist_items(client, "wrong_transfer")]

    assert any("Không chuyển sang tài khoản khác" in title for title in titles)
    assert any("ngân hàng" in title for title in titles)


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
