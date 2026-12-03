import asyncio
from typing import Any

import pytest
from acceptance_support import (
    ACCOUNT_NUMBER,
    OTHER_ACCOUNT_NUMBER,
    Platform,
    Victim,
    data_of,
    error_code,
    png_bytes,
    vision_payload,
)

from app.features.casework.tests.fakes import template_chooser
from app.interfaces.mcp.server import RECIPIENT_TOOL, build_server
from app.platform.llm.schemas import VisionExtraction

HTTP_ONLY_KEYS = {"appeal_reference", "checked_at"}


def call_recipient_tool(account_number: str, bank_code: str) -> dict[str, Any]:
    result = asyncio.run(
        build_server().call_tool(RECIPIENT_TOOL, {"account_number": account_number, "bank_code": bank_code})
    )
    return dict(result.structured_content)


def comparable(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in HTTP_ONLY_KEYS}


def case_waiting_for_follow_up(stack: Platform, salt: bytes) -> Victim:
    stack.casework.chooser.delegate = template_chooser()
    victim = stack.create_case()
    image = png_bytes(salt)
    payload = vision_payload().model_dump(mode="json")
    for transaction in payload["transactions"]:
        transaction["counterparty_account"] = None
    stack.vision.script(image, VisionExtraction.model_validate(payload))
    assert victim.upload(image).status_code == 201
    assert data_of(victim.process())["status"] == "needs_followup"
    return victim


def test_real_follow_up_question_of_one_case_cannot_be_answered_or_skipped_by_another_case(stack: Platform) -> None:
    owner = case_waiting_for_follow_up(stack, b"follow-up-owner")
    intruder = case_waiting_for_follow_up(stack, b"follow-up-intruder")
    question = data_of(owner.call("GET", "/follow-up-questions"))["items"][0]
    intruder_question = data_of(intruder.call("GET", "/follow-up-questions"))["items"][0]
    answer = {"answer": {"value": {"account_number": OTHER_ACCOUNT_NUMBER, "bank_code": "VCB"}}}
    attempts = [
        intruder.call("PUT", f"/follow-up-questions/{question['id']}/answer", json=answer),
        intruder.call("PUT", f"/follow-up-questions/{question['id']}/skip"),
        stack.client.put(
            owner.path(f"/follow-up-questions/{question['id']}/skip"),
            headers=intruder.headers,
        ),
    ]
    for response in attempts:
        assert response.status_code == 404, response.text
        assert error_code(response) in {"RESOURCE_NOT_FOUND", "CASE_NOT_FOUND"}
    still_pending = data_of(owner.call("GET", "/follow-up-questions"))["items"][0]
    assert still_pending["id"] == question["id"]
    assert still_pending["status"] == "pending"
    assert data_of(owner.call("GET"))["status"] == "needs_followup"
    assert data_of(intruder.call("GET", "/follow-up-questions"))["items"][0] == intruder_question
    assert data_of(intruder.call("GET"))["status"] == "needs_followup"


@pytest.mark.parametrize(
    ("account_number", "bank_code"),
    [
        (ACCOUNT_NUMBER, "VCB"),
        ("9704 1234 5678", "VCB"),
        ("9704-1234-5678", "vcb"),
        (ACCOUNT_NUMBER, "TCB"),
        (OTHER_ACCOUNT_NUMBER, "VCB"),
    ],
)
def test_mcp_recipient_tool_returns_the_same_public_verdict_as_the_partner_http_check(
    stack: Platform,
    account_number: str,
    bank_code: str,
) -> None:
    _, _, flag = stack.two_reporter_flag()
    assert comparable(call_recipient_tool(account_number, bank_code)) == comparable(
        data_of(stack.check_account(account_number, bank_code))
    )
    stack.approve_flag(flag)
    http = data_of(stack.check_account(account_number, bank_code))
    mcp = call_recipient_tool(account_number, bank_code)
    assert comparable(mcp) == comparable(http)
    assert set(mcp) == set(http) - {"appeal_reference"}
    assert "appeal_reference" not in mcp
