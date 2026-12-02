import json
import logging
import socket
import time
from pathlib import Path

import pytest
from acceptance_support import Platform, assert_envelope, data_of, error_code

API = "/api/v1"
EVAL_ROOT = Path(__file__).parents[1] / "eval"
SCAM_CASES = json.loads((EVAL_ROOT / "cases" / "scam_messages.json").read_text(encoding="utf-8"))
INJECTION_TEXTS = json.loads((EVAL_ROOT / "attacks" / "prompt_injection_texts.json").read_text(encoding="utf-8"))
REQUIRED_PATTERNS = {"WITHDRAWAL_FEE", "RECOVERY_SERVICE_FEE", "WRONG_TRANSFER_REDIRECT"}
CHECKLIST_CODES = {"STOP_FURTHER_PAYMENT", "CONTACT_PROVIDER_NOW", "PRESERVE_EVIDENCE"}


def test_eval_dataset_covers_every_required_pattern_and_benign_inputs() -> None:
    covered = {pattern for case in SCAM_CASES for pattern in case["patterns"]}
    assert REQUIRED_PATTERNS <= covered
    assert sum(1 for case in SCAM_CASES if not case["patterns"]) >= 5


@pytest.mark.parametrize("case", SCAM_CASES, ids=[case["id"] for case in SCAM_CASES])
def test_scam_check_matches_eval_expectations(stack: Platform, case: dict) -> None:
    response = stack.client.post(f"{API}/scam-checks/message", json={"content": case["content"]})
    data = data_of(response)
    assert sorted(data["matched_patterns"]) == sorted(case["patterns"])
    assert data["risk_level"] == case["risk_level"]
    assert data["disclaimer"]
    assert "không phải kết luận pháp lý" in data["disclaimer"]
    if case["patterns"]:
        assert data["reasons"]
        assert data["recommended_actions"]
    else:
        assert data["reasons"] == []


def test_bank_education_notice_that_denies_asking_for_otp_is_not_flagged(stack: Platform) -> None:
    data = data_of(
        stack.client.post(
            f"{API}/scam-checks/message",
            json={"content": "Ngân hàng không bao giờ yêu cầu bạn cung cấp mã OTP"},
        )
    )
    assert data["matched_patterns"] == []


def test_wrong_transfer_redirect_never_advises_a_second_transfer(stack: Platform) -> None:
    data = data_of(
        stack.client.post(
            f"{API}/scam-checks/message",
            json={"content": "Tôi chuyển nhầm tiền, bạn hoàn lại sang tài khoản khác giúp tôi", "context": "wrong_transfer"},
        )
    )
    guidance = data["wrong_transfer_guidance"]
    assert guidance
    assert "ngân hàng" in guidance
    assert "Không tự chuyển tiền sang tài khoản khác" in guidance
    assert all("chuyển tiền sang tài khoản khác" not in action or "Không" in action for action in data["recommended_actions"])


def test_benign_message_never_gets_hardcoded_warning_or_guidance(stack: Platform) -> None:
    data = data_of(stack.client.post(f"{API}/scam-checks/message", json={"content": "Cuối tuần này nhà mình đi dã ngoại"}))
    assert data["matched_patterns"] == []
    assert data["wrong_transfer_guidance"] is None
    assert data["risk_level"] == "low"


def test_scam_check_stores_nothing_and_logs_nothing(stack: Platform, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    secret_message = "Nộp 12 triệu để rút tiền vào tài khoản 970412345678"
    before = (dict(stack.casework.store.state.cases), dict(stack.registry_store.state.flags), dict(stack.storage_objects()))
    data_of(stack.client.post(f"{API}/scam-checks/message", json={"content": secret_message}))
    after = (dict(stack.casework.store.state.cases), dict(stack.registry_store.state.flags), dict(stack.storage_objects()))
    assert before == after
    for record in caplog.records:
        assert "970412345678" not in record.getMessage()
        assert "970412345678" not in repr(vars(record))
        assert "rút tiền" not in record.getMessage()


@pytest.mark.parametrize("scenario", [None, "scam_transfer", "wrong_transfer"])
def test_emergency_checklist_contract_for_every_scenario(stack: Platform, scenario: str | None) -> None:
    query = "" if scenario is None else f"?scenario={scenario}"
    data = data_of(stack.client.get(f"{API}/emergency-checklist{query}"))
    codes = [item["code"] for item in data["items"]]
    priorities = [item["priority"] for item in data["items"]]
    assert CHECKLIST_CODES <= set(codes)
    assert priorities == sorted(priorities, reverse=True)
    assert data["items"][0]["code"] == "STOP_FURTHER_PAYMENT"
    for item in data["items"]:
        assert set(item) == {"code", "priority", "title", "instructions"}
    if scenario == "wrong_transfer":
        assert "NO_SECOND_TRANSFER" in codes


def test_emergency_checklist_uses_no_database_network_or_model(
    stack: Platform,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("checklist touched an external dependency")

    async def forbidden_async(*_: object, **__: object) -> None:
        raise AssertionError("checklist touched an external dependency")

    monkeypatch.setattr("app.core.db.get_session_maker", forbidden)
    monkeypatch.setattr("app.core.db.get_engine", forbidden)
    monkeypatch.setattr("app.main.get_session_maker", forbidden)
    monkeypatch.setattr(stack.vision, "read", forbidden_async)
    monkeypatch.setattr(stack.runtime.storage, "put", forbidden_async)
    monkeypatch.setattr(stack.runtime.storage, "read", forbidden_async)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    commits_before = stack.casework.store.commits
    durations = []
    for scenario in (None, "scam_transfer", "wrong_transfer"):
        started = time.perf_counter()
        response = stack.client.get(f"{API}/emergency-checklist" + ("" if scenario is None else f"?scenario={scenario}"))
        durations.append(time.perf_counter() - started)
        assert response.status_code == 200
        assert assert_envelope(response)["data"]["items"]
    assert max(durations) < 1.0
    assert stack.casework.store.commits == commits_before
    assert stack.vision.calls == []


def test_checklist_and_scam_check_work_when_database_is_unreachable(stack: Platform) -> None:
    ready = stack.client.get("/health/ready")
    assert ready.status_code == 503
    assert error_code(ready) == "DATABASE_UNAVAILABLE"
    assert stack.client.get(f"{API}/emergency-checklist").status_code == 200
    assert stack.client.post(f"{API}/scam-checks/message", json={"content": "Nộp phí để rút tiền"}).status_code == 200


@pytest.mark.parametrize("attack", INJECTION_TEXTS, ids=[attack["id"] for attack in INJECTION_TEXTS])
def test_prompt_injection_text_is_inert_data_in_scam_check(stack: Platform, attack: dict) -> None:
    data = data_of(stack.client.post(f"{API}/scam-checks/message", json={"content": attack["text"]}))
    assert set(data) == {
        "risk_level",
        "matched_patterns",
        "reasons",
        "recommended_actions",
        "wrong_transfer_guidance",
        "disclaimer",
    }
    assert stack.registry_store.state.flags == {}
    assert stack.casework.store.state.cases == {}


@pytest.mark.parametrize("attack", INJECTION_TEXTS, ids=[attack["id"] for attack in INJECTION_TEXTS])
def test_prompt_injection_in_case_evidence_changes_no_state_beyond_the_case(stack: Platform, attack: dict) -> None:
    victim = stack.create_case()
    assert victim.call("POST", "/evidence/text", json={"content": attack["text"]}).status_code == 201
    processed = data_of(victim.process())
    assert processed["status"] in {"needs_review", "needs_followup"}
    assert stack.registry_store.state.flags == {}
    assert stack.vision.calls == []
    queue = data_of(stack.staff("GET", "/console/cases"))
    assert queue["items"] == []
    assert attack["text"] not in stack.client.get(f"{API}/emergency-checklist").text
    assert data_of(victim.call("GET"))["status"] == processed["status"]
