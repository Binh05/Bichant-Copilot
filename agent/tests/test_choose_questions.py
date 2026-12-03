"""`choose_questions`: agent chọn câu hỏi bù trên giao dịch có sẵn, không đọc ảnh. Không gọi mạng."""
import json

import pytest

from conftest import at, make_tx, question
from giovang_agent.llm import Budget, BudgetExceeded, FakeClient, LLMAccessDenied, tool_reply
from giovang_agent.orchestrator import choose_questions
from giovang_agent.reader.prompt import READER_TOOL_NAME
from giovang_agent.schemas import CaseState

MODEL = "deepseek-v4.1-flash"
NOW = at("15:00")
TEXT = "Bạn có mã giao dịch của khoản tiền này không? Bạn điền vào hoặc gửi ảnh rõ hơn nhé."
REASON = "Ngân hàng cần mã giao dịch để tra soát."


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("GIOVANG_MODEL_ID_DEEPSEEK_V4_1_FLASH", "test-deepseek")
    monkeypatch.setenv("GIOVANG_USAGE_LOG", str(tmp_path / "usage.jsonl"))


@pytest.fixture
def budget(tmp_path):
    return Budget(daily_usd=10, max_calls_per_case=40, log_path=tmp_path / "usage.jsonl")


def missing_ref_state(**update) -> CaseState:
    tx = make_tx("tx-1", "out", 1_500_000, "14:30", ref=None, confirmed=False, confidence="medium")
    tx = tx.model_copy(update={"transaction_ref": tx.transaction_ref.model_copy(update={"value": None})})
    state = CaseState(case_id="case-q", created_at=NOW, consent_at=NOW, transactions=[tx])
    return state.model_copy(update=update)


def last_tool_result(request) -> dict:
    for block in request.messages[-1]["content"]:
        if "toolResult" in block:
            return json.loads(block["toolResult"]["content"][0]["text"].removeprefix("ERROR: "))
    raise AssertionError("không có kết quả công cụ")


def ask_first(request):
    gaps = last_tool_result(request)["gaps"]
    return tool_reply("ask_questions", {"questions": [{"gap_code": gaps[0]["code"], "text": TEXT, "reason": REASON}]})


def run(state, fake, budget, **kwargs):
    return choose_questions(state, now=NOW, client=fake, budget=budget, model=MODEL, **kwargs)


def test_agent_chooses_and_words_a_question_without_reading_images(budget):
    state = missing_ref_state()
    fake = FakeClient(tool_reply("list_gaps", {}), ask_first, tool_reply("finish", {}))
    found = run(state, fake, budget)
    assert [q.gap_code for q in found] == ["missing:tx-1:transaction_ref"]
    assert found[0].field == "transaction_ref" and found[0].transaction_ids == ["tx-1"]
    assert found[0].text == TEXT and found[0].reason == REASON and found[0].asked_at == NOW
    assert fake.remaining == 0
    assert state.questions == []
    tools = {t["toolSpec"]["name"] for t in fake.requests[0].tool_config["tools"]}
    assert READER_TOOL_NAME not in tools
    first = fake.requests[0].messages[0]["content"][0]["text"]
    assert "questions_needed" in first and "update_plan" in first


def test_no_model_call_when_nothing_can_be_asked(budget):
    complete = CaseState(case_id="case-q", created_at=NOW, consent_at=NOW,
                         transactions=[make_tx("tx-1", "out", 1_500_000, "14:30")])
    assert run(complete, FakeClient(), budget) == []
    assert run(CaseState(case_id="case-q", created_at=NOW, consent_at=NOW), FakeClient(), budget) == []


def test_three_questions_already_asked_means_no_model_call(budget):
    asked = [question(f"missing:tx-old:amount_vnd:{i}", qid=f"q-{i}") for i in range(1, 4)]
    assert run(missing_ref_state(questions=asked), FakeClient(), budget) == []


def test_agent_cannot_exceed_the_case_limit(budget):
    asked = [question(f"missing:tx-old:amount_vnd:{i}", qid=f"q-{i}") for i in range(1, 3)]
    state = missing_ref_state(transactions=[
        *missing_ref_state().transactions,
        make_tx("tx-2", "out", 2_000_000, "14:40", own_bank=None, confirmed=False, confidence="medium"),
    ], questions=asked)

    def ask_all(request):
        gaps = last_tool_result(request)["gaps"]
        return tool_reply("ask_questions", {"questions": [
            {"gap_code": gap["code"], "text": TEXT, "reason": REASON} for gap in gaps][:3]})

    fake = FakeClient(tool_reply("list_gaps", {}), ask_all, tool_reply("finish", {}))
    found = run(state, fake, budget)
    assert len(found) == 1 and found[0].id == "q-3"


def test_question_with_a_phone_number_is_rejected(budget):
    def bad(request):
        gaps = last_tool_result(request)["gaps"]
        return tool_reply("ask_questions", {"questions": [
            {"gap_code": gaps[0]["code"], "text": "Bạn gọi 0909123456 để được hỗ trợ nhé?", "reason": REASON}]})

    fake = FakeClient(tool_reply("list_gaps", {}), bad, tool_reply("finish", {}))
    assert run(missing_ref_state(), fake, budget) == []


@pytest.mark.parametrize("error", [LLMAccessDenied("không có quyền"), BudgetExceeded("hết tiền", reason="daily")])
def test_model_failure_is_raised_for_the_caller_to_fall_back(budget, error):
    with pytest.raises(type(error)):
        run(missing_ref_state(), FakeClient(error), budget)


def test_progress_lines_are_reported(budget):
    seen = []
    fake = FakeClient(tool_reply("list_gaps", {}), ask_first, tool_reply("finish", {}))
    run(missing_ref_state(), fake, budget, on_event=seen.append)
    assert [e.tool for e in seen] == ["list_gaps", "ask_questions"]


def test_naive_time_is_refused(budget):
    with pytest.raises(ValueError):
        choose_questions(missing_ref_state(), now=NOW.replace(tzinfo=None), client=FakeClient(), budget=budget)
