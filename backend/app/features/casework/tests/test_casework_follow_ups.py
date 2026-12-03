import json
import logging
import time
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from giovang_agent.llm import (
    Budget,
    BudgetExceeded,
    ConverseRequest,
    ConverseResponse,
    FakeClient,
    LLMAccessDenied,
    LLMError,
    tool_reply,
)

from app.features.casework.domain.records import FollowUpQuestion
from app.features.casework.domain.states import (
    QuestionAuthor,
    QuestionStatus,
    QuestionTarget,
)
from app.features.casework.infrastructure.agent_questions import LibraryQuestionChooser
from app.features.casework.tests.fakes import (
    SilentChooser,
    World,
    build_world,
    template_chooser,
)
from app.features.casework.tests.support import (
    ACCOUNT,
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    vision_output,
)

NO_CODE_ROWS: Any = (
    ("outgoing", 1_500_000, "2026-11-29T14:20:00+07:00", None),
    ("outgoing", 5_000_000, "2026-11-29T14:48:00+07:00", None),
)
TEXT = "Bạn có mã giao dịch của khoản tiền này không? Bạn điền vào hoặc gửi ảnh rõ hơn nhé."
REASON = "Ngân hàng cần mã giao dịch để tra soát."
FIRST_TEMPLATE = "Mã giao dịch của khoản 1.500.000đ lúc 14:20 là gì? Bạn điền vào hoặc gửi ảnh rõ hơn nhé."


def usage(tmp_path: Path) -> Budget:
    return Budget(daily_usd=1.0, max_calls_per_case=40, log_path=tmp_path / "usage.jsonl")


def gap_world(chooser: Any, rows: Any = NO_CODE_ROWS) -> World:
    world = build_world(vision_output(transactions=rows))
    world.chooser.delegate = chooser
    world.clock.advance(timedelta(hours=1))
    return world


def processed(chooser: Any, rows: Any = NO_CODE_ROWS, world: World | None = None) -> CaseClient:
    current = world or gap_world(chooser, rows)
    client, _ = build_client(current)
    case = create_case(client, current)
    assert case.upload(png_bytes(b"gaps")).status_code == 201
    response = case.process()
    assert response.status_code == 200, response.text
    return case


def questions(case: CaseClient) -> list[dict[str, Any]]:
    return list(assert_envelope(case.call("GET", "/follow-up-questions"))["data"]["items"])


def answer(case: CaseClient, question: dict[str, Any], value: Any) -> Any:
    return case.call("PUT", f"/follow-up-questions/{question['id']}/answer", json={"answer": {"value": value}})


def last_tool_result(request: ConverseRequest) -> dict[str, Any]:
    for block in request.messages[-1]["content"]:
        if "toolResult" in block:
            return dict(json.loads(block["toolResult"]["content"][0]["text"]))
    raise AssertionError("no tool result")


def ask_codes(count: int) -> Any:
    def ask(request: ConverseRequest) -> ConverseResponse:
        gaps = last_tool_result(request)["gaps"]
        return tool_reply(
            "ask_questions",
            {"questions": [{"gap_code": gap["code"], "text": TEXT, "reason": REASON} for gap in gaps[:count]]},
        )

    return ask


def agent_chooser(fake: FakeClient, tmp_path: Path) -> LibraryQuestionChooser:
    budget = usage(tmp_path)
    return LibraryQuestionChooser(client_factory=lambda: fake, budget_factory=lambda: budget)


def failing_chooser(error: LLMError, tmp_path: Path) -> LibraryQuestionChooser:
    return agent_chooser(FakeClient(error), tmp_path)


def add_question(case: CaseClient, target: QuestionTarget | None, transaction_ids: tuple[UUID, ...], number: int) -> UUID:
    question = FollowUpQuestion(
        id=case.world.runtime.new_id(),
        case_id=UUID(case.case_id),
        sequence_no=number,
        question="Câu hỏi",
        reason="Lý do",
        answer=None,
        status=QuestionStatus.PENDING,
        answered_at=None,
        created_at=case.world.clock(),
        target_field=target,
        target_transaction_ids=transaction_ids,
        gap_code=f"test:{number}",
        allow_upload=True,
        written_by=QuestionAuthor.AI,
    )
    case.world.store.state.questions[question.id] = question
    return question.id


def test_agent_chooses_and_words_questions_outside_any_transaction(tmp_path: Path) -> None:
    holder: dict[str, World] = {}
    seen: list[int] = []

    def first(request: ConverseRequest) -> ConverseResponse:
        seen.append(holder["world"].store.open_transactions)
        return tool_reply("list_gaps", {})

    fake = FakeClient(first, ask_codes(1), tool_reply("finish", {}))
    world = gap_world(agent_chooser(fake, tmp_path))
    holder["world"] = world
    case = processed(None, world=world)
    data = assert_envelope(case.call("GET"))["data"]
    assert data["status"] == "needs_followup" and data["progress"]["pending_question_count"] == 1
    [question] = questions(case)
    transaction_ids = {item["id"] for item in case.review()["transactions"]}
    assert question["question"] == TEXT and question["reason"] == REASON
    assert question["target_field"] == "transaction_code" and question["written_by"] == "ai"
    assert question["allow_upload"] is True and question["sequence_no"] == 1
    assert len(question["transaction_ids"]) == 1 and question["transaction_ids"][0] in transaction_ids
    assert seen == [0] and fake.remaining == 0
    stored = next(iter(world.store.state.questions.values()))
    assert stored.gap_code == f"missing:{question['transaction_ids'][0]}:transaction_ref"
    blocked = case.call("POST", "/confirm")
    assert blocked.status_code == 409


def test_processing_response_counts_the_new_questions_and_replays_them(tmp_path: Path) -> None:
    world = gap_world(template_chooser())
    client, _ = build_client(world)
    case = create_case(client, world)
    assert case.upload(png_bytes(b"gaps")).status_code == 201
    first = assert_envelope(case.process("process-key-0001"))["data"]
    assert first["status"] == "needs_followup" and first["pending_question_count"] == 2
    again = assert_envelope(case.process("process-key-0001"))["data"]
    assert again == first
    assert len(world.store.state.questions) == 2


def test_answer_is_written_into_the_target_transaction(tmp_path: Path) -> None:
    fake = FakeClient(tool_reply("list_gaps", {}), ask_codes(1), tool_reply("finish", {}))
    case = processed(agent_chooser(fake, tmp_path))
    [question] = questions(case)
    response = answer(case, question, " FT26112900001 ")
    data = assert_envelope(response)["data"]
    assert response.status_code == 200 and data["status"] == "answered"
    assert data["answer"] == {"value": "FT26112900001"}
    target = next(item for item in case.review()["transactions"] if item["id"] == question["transaction_ids"][0])
    assert target["transaction_code"] == "FT26112900001" and target["version"] == 2
    assert target["transaction_code_evidence_id"] is None
    assert assert_envelope(case.call("GET"))["data"]["status"] == "needs_review"
    assert answer(case, question, "FT26112900001").status_code == 200
    changed = answer(case, question, "FT999999")
    assert changed.status_code == 409 and error_code(changed) == "INVALID_CASE_STATE"


@pytest.mark.parametrize(
    ("target", "bad_values", "good_value", "check"),
    [
        (QuestionTarget.AMOUNT_VND, ["100", 0, 1.5, True, -5], 2_000_000, ("amount_vnd", 2_000_000)),
        (
            QuestionTarget.OCCURRED_AT,
            ["2026-11-29T14:25:00", "hôm qua", 5],
            "2026-11-29T14:25:00+07:00",
            ("occurred_at", "2026-11-29T07:25:00Z"),
        ),
        (QuestionTarget.TRANSACTION_CODE, ["", "   ", 5, "x" * 101], " FT9 ", ("transaction_code", "FT9")),
        (QuestionTarget.BANK_NAME, ["", "Viet com bank!", 5], "tcb", ("bank_name", "TCB")),
        (
            QuestionTarget.COUNTERPARTY_ACCOUNT,
            ["970412345678", {"account_number": "1", "bank_code": "VCB"}, {"account_number": "970412345678"}],
            ACCOUNT,
            ("counterparty_account_masked", "VCB •••• 5678"),
        ),
        (QuestionTarget.DIRECTION, ["sideways", 1], "incoming", ("direction", "incoming")),
    ],
)
def test_answers_are_validated_against_the_target_field(
    target: QuestionTarget,
    bad_values: list[Any],
    good_value: Any,
    check: tuple[str, Any],
) -> None:
    case = processed(SilentChooser())
    transaction = case.review()["transactions"][0]
    question_id = add_question(case, target, (UUID(transaction["id"]),), 1)
    question = {"id": str(question_id)}
    for value in bad_values:
        response = answer(case, question, value)
        assert response.status_code == 422, value
        assert error_code(response) == "FIELD_VALUE_INVALID"
        assert response.json()["error"]["details"][0]["field"] == "answer.value"
    assert case.world.store.state.questions[question_id].status is QuestionStatus.PENDING
    assert answer(case, question, good_value).status_code == 200
    updated = next(item for item in case.review()["transactions"] if item["id"] == transaction["id"])
    key, expected = check
    assert updated[key] == expected


def test_account_answer_also_becomes_a_confirmed_recipient_for_documents() -> None:
    case = processed(SilentChooser())
    transaction = case.review()["transactions"][0]
    question = {"id": str(add_question(case, QuestionTarget.COUNTERPARTY_ACCOUNT, (UUID(transaction["id"]),), 1))}
    assert answer(case, question, {"account_number": "111122223333", "bank_code": "tcb"}).status_code == 200
    recipients = [
        item for item in case.review()["fields"]
        if item["field_key"] == "recipient.account_number" and item["status"] == "confirmed"
    ]
    assert [item["confirmed_value"] for item in recipients] == [{"account_number": "111122223333", "bank_code": "TCB"}]


def test_role_question_accepts_only_yes_or_no_and_leaves_money_untouched() -> None:
    case = processed(SilentChooser())
    before = case.review()["transactions"][0]
    question = {"id": str(add_question(case, QuestionTarget.ROLE, (UUID(before["id"]),), 1))}
    for value in ("yes", "có", 1, None):
        response = answer(case, question, value)
        assert response.status_code == 422, value
        assert response.json()["error"]["details"][0]["code"] == "YES_NO_REQUIRED"
    data = assert_envelope(answer(case, question, False))["data"]
    assert data["answer"] == {"value": False} and data["status"] == "answered"
    after = next(item for item in case.review()["transactions"] if item["id"] == before["id"])
    assert after == before


@pytest.mark.parametrize(
    "error",
    [LLMAccessDenied("không có quyền"), BudgetExceeded("hết tiền", reason="daily")],
    ids=["model-error", "budget"],
)
def test_model_failure_falls_back_to_template_questions(
    error: LLMError,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    case = processed(failing_chooser(error, tmp_path))
    items = questions(case)
    assert items[0]["question"] == FIRST_TEMPLATE
    assert "5.000.000đ lúc 14:48" in items[1]["question"]
    assert all(item["written_by"] == "rules" and item["target_field"] == "transaction_code" for item in items)
    assert all(item["reason"] == REASON for item in items)
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert "Follow-up questions used templates because the model did not answer" in warnings
    assert ACCOUNT["account_number"] not in caplog.text


def test_slow_model_falls_back_to_template_questions(tmp_path: Path) -> None:
    def slow(request: ConverseRequest) -> ConverseResponse:
        time.sleep(0.3)
        return tool_reply("finish", {})

    budget = usage(tmp_path)
    chooser = LibraryQuestionChooser(
        client_factory=lambda: FakeClient(slow), budget_factory=lambda: budget, timeout_seconds=lambda: 0.05
    )
    case = processed(chooser)
    assert questions(case)[0]["question"] == FIRST_TEMPLATE


def test_complete_case_asks_nothing_and_never_calls_the_model() -> None:
    def fail() -> Any:
        raise AssertionError("model must not be called")

    rows = (("outgoing", 1_500_000, "2026-11-29T14:20:00+07:00", "FT0003"),)
    case = processed(LibraryQuestionChooser(client_factory=fail), rows)
    assert questions(case) == []
    assert assert_envelope(case.call("GET"))["data"]["status"] == "needs_review"


def test_three_questions_per_case_are_counted_in_the_database(tmp_path: Path) -> None:
    world = gap_world(template_chooser())
    client, _ = build_client(world)
    case = create_case(client, world)
    assert case.upload(png_bytes(b"first")).status_code == 201
    assert case.process("process-key-0001").status_code == 200
    assert len(questions(case)) == 2
    world.vision.output = vision_output(transactions=(("outgoing", 700_000, "2026-11-29T14:30:00+07:00", None),))
    assert case.upload(png_bytes(b"second")).status_code == 201
    assert case.process("process-key-0002").status_code == 200
    items = questions(case)
    assert [item["sequence_no"] for item in items] == [1, 2, 3]
    assert len({(item["target_field"], tuple(item["transaction_ids"])) for item in items}) == 3
    counting = SilentChooser()
    world.chooser.delegate = counting
    world.vision.output = vision_output(transactions=(("outgoing", 900_000, "2026-11-29T14:40:00+07:00", None),))
    assert case.upload(png_bytes(b"third")).status_code == 201
    assert case.process("process-key-0003").status_code == 200
    assert len(questions(case)) == 3 and counting.calls == []


def test_agent_cannot_go_past_the_case_limit(tmp_path: Path) -> None:
    case = processed(SilentChooser())
    transaction_ids = tuple(UUID(item["id"]) for item in case.review()["transactions"])
    add_question(case, QuestionTarget.BANK_NAME, transaction_ids[:1], 1)
    add_question(case, QuestionTarget.BANK_NAME, transaction_ids[1:], 2)
    fake = FakeClient(tool_reply("list_gaps", {}), ask_codes(2), tool_reply("finish", {}))
    case.world.chooser.delegate = agent_chooser(fake, tmp_path)
    case.world.vision.output = vision_output(transactions=(("outgoing", 700_000, "2026-11-29T14:30:00+07:00", None),))
    assert case.upload(png_bytes(b"more")).status_code == 201
    assert case.process("process-key-0002").status_code == 200
    items = questions(case)
    assert [item["sequence_no"] for item in items] == [1, 2, 3]
    assert items[2]["written_by"] == "ai"


def test_questions_of_one_case_cannot_be_touched_with_another_case_token() -> None:
    owner = processed(template_chooser())
    intruder = processed(template_chooser())
    question = questions(owner)[0]
    attempts = [
        intruder.call("PUT", f"/follow-up-questions/{question['id']}/answer", json={"answer": {"value": "FT1234"}}),
        intruder.call("PUT", f"/follow-up-questions/{question['id']}/skip"),
        intruder.client.put(owner.path(f"/follow-up-questions/{question['id']}/skip"), headers=intruder.headers),
        intruder.client.put(owner.path("/reporter"), headers=intruder.headers, json={"full_name": "A", "phone": "0912345678"}),
    ]
    for response in attempts:
        assert response.status_code == 404, response.text
        assert error_code(response) in {"RESOURCE_NOT_FOUND", "CASE_NOT_FOUND"}
    assert questions(owner)[0] == question


def test_skip_still_works_and_unknown_question_is_not_found() -> None:
    case = processed(template_chooser())
    first, second = questions(case)
    skipped = assert_envelope(case.call("PUT", f"/follow-up-questions/{first['id']}/skip"))["data"]
    assert skipped["status"] == "skipped"
    assert case.call("PUT", f"/follow-up-questions/{first['id']}/skip").status_code == 200
    assert answer(case, first, "FT1234").status_code == 409
    assert case.call("PUT", f"/follow-up-questions/{second['id']}/skip").status_code == 200
    assert assert_envelope(case.call("GET"))["data"]["status"] == "needs_review"
    missing = case.call("PUT", "/follow-up-questions/00000000-0000-4000-8000-000000000000/skip")
    assert missing.status_code == 404 and error_code(missing) == "RESOURCE_NOT_FOUND"


def test_question_about_a_deleted_transaction_must_be_skipped() -> None:
    case = processed(template_chooser())
    question = questions(case)[0]
    evidence_id = next(iter(case.world.store.state.evidence))
    assert case.call("DELETE", f"/evidence/{evidence_id}").status_code == 200
    response = answer(case, question, "FT1234")
    assert response.status_code == 409
    assert response.json()["error"]["details"][0]["code"] == "TRANSACTION_NOT_FOUND"
    assert case.call("PUT", f"/follow-up-questions/{question['id']}/skip").status_code == 200


def test_question_without_a_target_can_only_be_skipped() -> None:
    case = processed(SilentChooser())
    question = {"id": str(add_question(case, None, (), 1))}
    response = answer(case, question, "Nguyen Thi Lan")
    assert response.status_code == 409 and error_code(response) == "INVALID_CASE_STATE"
    assert case.call("PUT", f"/follow-up-questions/{question['id']}/skip").status_code == 200
