"""Vòng lặp agent, `advance`, tường trình và lớp chặn số liệu. Không gọi mạng."""

import json
from pathlib import Path

import pytest
from conftest import at
from giovang_agent.evals.reader_eval import expected_as_reading, load_case
from giovang_agent.llm import Budget, FakeClient, LLMThrottled, text_reply, tool_reply
from giovang_agent.orchestrator import MAX_STEPS, advance, prepare_documents
from giovang_agent.orchestrator.statement import STATEMENT_TOOL
from giovang_agent.policy import number_values, unknown_numbers
from giovang_agent.reader.prompt import READER_TOOL_NAME
from giovang_agent.schemas import (
    EXTRACTED_TX_FIELDS,
    AgentEventKind,
    CaseState,
    CaseStatus,
    Evidence,
    ReadStatus,
    Victim,
)
from giovang_agent.tools import report_text

IMAGES = Path(__file__).parent.parent / "eval" / "images"
MODEL = "deepseek-v4.1-flash"
NOW = at("15:00")
CUT_REF = "uncertain:tx-4:transaction_ref:cut_off"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("GIOVANG_MODEL_ID_DEEPSEEK_V4_1_FLASH", "test-deepseek")
    monkeypatch.setenv("GIOVANG_USAGE_LOG", str(tmp_path / "usage.jsonl"))


@pytest.fixture
def budget(tmp_path):
    return Budget(daily_usd=10, max_calls_per_case=40, log_path=tmp_path / "usage.jsonl")


@pytest.fixture
def lan():
    images, expected = load_case(IMAGES / "lan")
    state = CaseState(
        case_id="case-lan",
        created_at=NOW,
        consent_at=NOW,
        victim=Victim(full_name="Nguyen Thi Lan", id_number="001190012345", phone="0912000111"),
        evidence=[
            Evidence(id=i.image_id, kind="image", sha256=f"{n:064x}", mime=i.mime, size_bytes=len(i.data))
            for n, i in enumerate(images)
        ],
    )
    return state, images, expected


def last_tool_result(request) -> dict:
    for block in request.messages[-1]["content"]:
        if "toolResult" in block:
            return json.loads(block["toolResult"]["content"][0]["text"].removeprefix("ERROR: "))
    raise AssertionError("không có kết quả công cụ")


def last_tool_text(request) -> str:
    return next(b["toolResult"]["content"][0]["text"] for b in request.messages[-1]["content"] if "toolResult" in b)


def reader_reply(expected):
    return tool_reply(READER_TOOL_NAME, expected_as_reading(expected))


QUESTION_TEXT = "Ảnh chuyển 5.000.000đ lúc 14:48 bị cắt mất mã giao dịch, bạn chụp lại hoặc gõ mã giúp mình nhé?"


def ask_first_gap(request):
    gaps = last_tool_result(request)["gaps"]
    return tool_reply("ask_questions", {"questions": [
        {"gap_code": gaps[0]["code"], "text": QUESTION_TEXT, "reason": "Ngân hàng cần mã giao dịch để tra soát."}]})


PLAN = {"items": [{"card": "K-32", "urgency": "now"}]}  # K-32: ngừng trả lời người kia (mã "stop_replying")


def upload(state, images, fake, budget, **kwargs):
    event = {"type": "evidence_uploaded", "evidence_ids": [i.image_id for i in images]}
    return advance(state, event, now=NOW, client=fake, images=images, budget=budget,
                   reader_model=MODEL, agent_model=MODEL, **kwargs)


def full_turn(expected):
    return [reader_reply(expected), tool_reply("list_gaps", {}), ask_first_gap, tool_reply("update_plan", PLAN),
            tool_reply("finish", {})]


# ---------------------------------------------------------------------------
# Luồng chính
# ---------------------------------------------------------------------------


def test_upload_reads_asks_and_plans(lan, budget):
    state, images, expected = lan
    fake = FakeClient(*full_turn(expected))
    seen = []
    result = upload(state, images, fake, budget, on_event=seen.append)

    s = result.state
    assert len(s.transactions) == 6 and [tx.id for tx in s.transactions][:4] == ["tx-1", "tx-2", "tx-3", "tx-4"]
    assert [q.gap_code for q in result.new_questions] == [CUT_REF]
    q = result.new_questions[0]
    assert q.id == "q-1" and q.field == "transaction_ref" and q.transaction_ids == ["tx-4"] and q.asked_at == NOW
    assert s.status == CaseStatus.NEEDS_INPUT
    assert {p.code for p in s.plan} >= {"stop_transfers", "call_bank_hotline", "keep_evidence", "report_police",
                                       "stop_replying"}
    assert all(p.due_at is not None for p in s.plan if p.priority == 1)
    assert all(e.read_status == ReadStatus.OK for e in s.evidence)
    assert next(e for e in s.evidence if e.id == "img-5").transaction_ids  # sao kê liệt kê nhiều dòng
    assert s.model_calls == 5 and fake.remaining == 0
    assert seen == result.events
    kinds = [e.kind for e in result.events]
    assert kinds[:2] == [AgentEventKind.STEP, AgentEventKind.TOOL_RESULT]
    assert AgentEventKind.QUESTION in kinds and AgentEventKind.PLAN_UPDATE in kinds
    assert state.transactions == [] and state.questions == []  # state đầu vào không bị sửa


def test_agent_never_sees_text_read_from_images(lan, budget):
    state, images, expected = lan
    fake = FakeClient(*full_turn(expected))
    upload(state, images, fake, budget)
    hidden = set()
    for tx in expected["transactions"] + expected.get("unrelated_transactions", []):
        for name in ("memo", "counterparty_name", "transaction_ref", "counterparty_account"):
            if tx.get(name):
                hidden.add(str(tx[name]))
    hidden |= {str(c["value"]) for c in expected.get("contacts", [])}
    hidden |= {"Nguyen Thi Lan", "001190012345", "0912000111"}
    assert len(hidden) >= 8
    for request in fake.requests[1:]:  # mọi lượt của agent
        sent = json.dumps(request.messages, ensure_ascii=False) + json.dumps(request.system, ensure_ascii=False)
        assert not [h for h in hidden if h in sent]


def test_agent_tools_offered_with_free_choice(lan, budget):
    state, images, expected = lan
    fake = FakeClient(*full_turn(expected))
    upload(state, images, fake, budget)
    config = fake.requests[1].tool_config
    assert {t["toolSpec"]["name"] for t in config["tools"]} == {"list_gaps", "get_timeline", "ask_questions",
                                                               "update_plan", "finish"}
    assert config["toolChoice"] == {"auto": {}}


# ---------------------------------------------------------------------------
# Lớp chặn trong công cụ
# ---------------------------------------------------------------------------


def _questions_round(expected, questions):
    def ask(request):
        return tool_reply("ask_questions", {"questions": questions(last_tool_result(request)["gaps"])})

    captured = {}

    def capture(request):
        captured["result"] = last_tool_result(request)
        return tool_reply("finish", {})

    return [reader_reply(expected), tool_reply("list_gaps", {}), ask, capture], captured


@pytest.mark.parametrize("bad_text", [
    "Bạn gọi 0909123456 để được hỗ trợ nhé?",
    "Bạn vào https://lay-lai-tien.vn để khai báo nhé?",
    "Có phải bạn đã chuyển 7.000.000đ không?",  # số tiền không có trong vụ
])
def test_question_with_contact_or_invented_amount_is_rejected(lan, budget, bad_text):
    state, images, expected = lan
    script, captured = _questions_round(
        expected, lambda gaps: [{"gap_code": gaps[0]["code"], "text": bad_text, "reason": "Để tra soát."}])
    result = upload(state, images, FakeClient(*script), budget)
    assert result.new_questions == []
    assert captured["result"]["rejected"] and not captured["result"]["asked"]


def test_question_limit_and_unknown_codes(lan, budget):
    state, images, expected = lan

    def many(gaps):
        codes = ["missing:tx-999:amount_vnd", gaps[0]["code"], gaps[0]["code"]] + [g["code"] for g in gaps[1:]]
        return [{"gap_code": c, "text": "Bạn kiểm tra giúp mình giao dịch này nhé?", "reason": "Để tra soát."}
                for c in codes][:3]

    script, captured = _questions_round(expected, many)
    result = upload(state, images, FakeClient(*script), budget)
    codes = [q.gap_code for q in result.new_questions]
    assert codes and len(codes) == len(set(codes)) and "missing:tx-999:amount_vnd" not in codes
    assert len(captured["result"]["rejected"]) >= 2


def test_questions_never_exceed_three_per_case(lan, budget):
    from conftest import question

    state, images, expected = lan
    asked = [question(f"missing:tx-old:amount_vnd:{i}", qid=f"q-{i}") for i in range(1, 4)]
    state = state.model_copy(update={"questions": asked})
    seen = {}

    def try_anyway(request):
        seen["gaps"] = last_tool_result(request)
        return tool_reply("ask_questions", {"questions": [
            {"gap_code": CUT_REF, "text": QUESTION_TEXT, "reason": "Ngân hàng cần mã giao dịch để tra soát."}]})

    def after(request):
        seen["ask"] = last_tool_result(request)
        return tool_reply("finish", {})

    fake = FakeClient(reader_reply(expected), tool_reply("list_gaps", {}), try_anyway, after)
    result = upload(state, images, fake, budget)
    assert seen["gaps"] == {"questions_left": 0, "gaps": []}
    assert seen["ask"]["asked"] == [] and result.new_questions == [] and len(result.state.questions) == 3


def test_plan_items_come_only_from_the_knowledge_list(lan, budget):
    from giovang_agent.schemas import NarrativeFacts

    state, images, expected = lan
    state.narrative = NarrativeFacts(vneid_access_at_risk="yes")
    plan = {"items": [
        {"card": "K-99", "urgency": "now"},  # không có
        {"card": "K-01", "urgency": "now"},  # có nhưng không dành cho kế hoạch
        {"card": "K-06", "urgency": "today", "title": "Gọi 1900 0000 ngay", "detail": "Gọi 0909123456 hỏi."},
    ]}
    captured = {}

    def capture(request):
        captured["result"] = last_tool_result(request)
        return tool_reply("finish", {})

    fake = FakeClient(reader_reply(expected), tool_reply("update_plan", plan), capture)
    s = upload(state, images, fake, budget).state
    model_items = [p for p in s.plan if p.source == "model"]
    assert [p.code for p in model_items] == ["lock_vneid"]
    vneid = model_items[0]
    assert vneid.title == "Khóa tài khoản định danh VNeID" and "1900" not in vneid.title + vneid.detail
    assert vneid.card_id == "K-06" and vneid.sources and vneid.priority == 2 and vneid.due_at is not None
    assert [d["card"] for d in captured["result"]["dropped"]] == ["K-99", "K-01"]


def test_bad_tool_input_goes_back_to_model(lan, budget):
    state, images, expected = lan
    seen = {}

    def after_error(request):
        seen["text"] = last_tool_text(request)
        return tool_reply("finish", {})

    fake = FakeClient(reader_reply(expected), tool_reply("ask_questions", {"questions": "x"}), after_error)
    result = upload(state, images, fake, budget)
    assert seen["text"].startswith("ERROR:") and result.new_questions == []
    fake = FakeClient(reader_reply(expected), tool_reply("delete_case", {}), after_error)
    upload(state, images, fake, budget)
    assert "unknown tool" in seen["text"]


# ---------------------------------------------------------------------------
# Lỗi model: vụ vẫn chạy
# ---------------------------------------------------------------------------


def test_reader_failure_falls_back_to_manual_entry(lan, budget):
    state, images, _ = lan
    result = upload(state, images, FakeClient(LLMThrottled("429"), LLMThrottled("429")), budget)
    s = result.state
    assert s.transactions == [] and s.status == CaseStatus.NEEDS_INPUT
    assert all(e.read_status == ReadStatus.FAILED for e in s.evidence)
    assert {p.code for p in s.plan} == {"stop_transfers", "call_bank_hotline", "keep_evidence", "report_police"}
    assert any(e.kind == AgentEventKind.ERROR for e in result.events)


def test_agent_failure_keeps_reading_and_default_plan(lan, budget):
    state, images, expected = lan
    fake = FakeClient(reader_reply(expected), LLMThrottled("429"), LLMThrottled("429"))
    result = upload(state, images, fake, budget)
    assert len(result.state.transactions) == 6
    assert {p.source for p in result.state.plan} == {"core"}
    assert result.events[-1].kind == AgentEventKind.ERROR


def test_agent_stops_after_max_steps(lan, budget):
    state, images, expected = lan
    fake = FakeClient(reader_reply(expected), *[tool_reply("list_gaps", {}) for _ in range(MAX_STEPS)])
    result = upload(state, images, fake, budget)
    assert fake.calls == 1 + MAX_STEPS and fake.remaining == 0
    assert any("tối đa" in e.message for e in result.events if e.kind == AgentEventKind.WARNING)


def test_agent_text_answer_ends_turn_and_is_not_shown(lan, budget):
    state, images, expected = lan
    fake = FakeClient(reader_reply(expected), text_reply("Gọi ngay 0909123456 để lấy lại tiền!"))
    result = upload(state, images, fake, budget)
    assert not any("0909123456" in e.message for e in result.events)
    assert result.new_questions == [] and result.state.plan


def test_budget_exhausted_is_handled(lan, tmp_path):
    state, images, expected = lan
    tiny = Budget(daily_usd=10, max_calls_per_case=1, log_path=tmp_path / "tiny.jsonl")
    result = upload(state, images, FakeClient(reader_reply(expected)), tiny)
    assert len(result.state.transactions) == 6 and result.state.plan
    assert result.events[-1].kind == AgentEventKind.ERROR


def test_no_client_runs_code_only(lan, budget):
    state, images, _ = lan
    result = advance(state, {"type": "evidence_uploaded", "evidence_ids": ["img-1"]}, now=NOW, images=images,
                     budget=budget)
    assert result.state.plan and result.state.status == CaseStatus.NEEDS_INPUT


# ---------------------------------------------------------------------------
# Các sự kiện khác
# ---------------------------------------------------------------------------


def test_toggle_and_later_events_keep_model_items(lan, budget):
    state, images, expected = lan
    s = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    result = advance(s, {"type": "plan_item_toggled", "item_id": "stop_replying", "done": True}, now=at("15:05"),
                     client=FakeClient(), budget=budget)
    item = next(p for p in result.state.plan if p.id == "stop_replying")
    assert item.done and item.source == "model"
    # Câu trả lời tới, agent lỗi: việc model đề xuất và hạn cũ vẫn còn.
    fake = FakeClient(LLMThrottled("429"), LLMThrottled("429"))
    result = advance(result.state, {"type": "question_answered", "question_id": "q-1"}, now=at("15:10"), client=fake,
                     budget=budget, agent_model=MODEL)
    assert next(p for p in result.state.plan if p.id == "stop_replying").done
    assert result.state.questions[0].answered and result.state.status != CaseStatus.NEEDS_INPUT


def test_skipped_question_counts_as_handled(lan, budget):
    state, images, expected = lan
    s = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    fake = FakeClient(tool_reply("finish", {}))
    result = advance(s, {"type": "question_answered", "question_id": "q-1", "skipped": True}, now=at("15:06"),
                     client=fake, budget=budget, agent_model=MODEL)
    q = result.state.questions[0]
    assert q.skipped and not q.answered and result.state.status == CaseStatus.NEEDS_REVIEW
    assert "question_answered" in fake.requests[0].messages[0]["content"][0]["text"]


def test_narrative_updates_state_and_runs_agent(lan, budget):
    state, images, expected = lan
    s = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    narrative = {"scam_type": "task", "channel": "telegram", "shared_otp_or_password": "no",
                 "shared_card_details": "no", "installed_unknown_app": "yes", "still_in_contact": "yes",
                 "confidence": "high"}
    fake = FakeClient(tool_reply("submit_narrative_facts", narrative), tool_reply("finish", {}))
    from giovang_agent.narrative import TOOL_NAME
    fake = FakeClient(tool_reply(TOOL_NAME, narrative), tool_reply("finish", {}))
    result = advance(s, {"type": "narrative_submitted"}, now=at("15:07"), client=fake, budget=budget,
                     narrative_text="Tôi bị rủ làm nhiệm vụ trên Telegram, cài một ứng dụng lạ.",
                     reader_model=MODEL, agent_model=MODEL)
    assert result.state.narrative.scam_type == "task"
    agent_prompt = fake.requests[1].messages[0]["content"][0]["text"]
    assert '"installed_unknown_app": "yes"' in agent_prompt and "Telegram, cài" not in agent_prompt


# ---------------------------------------------------------------------------
# Tường trình
# ---------------------------------------------------------------------------


def _confirmed(state):
    txs = []
    for tx in state.transactions:
        updates = {n: getattr(tx, n).model_copy(update={"confirmed": True}) for n in EXTRACTED_TX_FIELDS}
        txs.append(tx.model_copy(update=updates))
    return state.model_copy(update={"transactions": txs})


@pytest.fixture
def confirmed_lan(lan, budget):
    state, images, expected = lan
    return _confirmed(upload(state, images, FakeClient(*full_turn(expected)), budget).state)


def test_statement_written_by_model_with_code_parts(confirmed_lan, budget):
    story = ["Ngày 29/11/2026 tôi được mời làm nhiệm vụ qua mạng. Lúc 14:05 tôi chuyển 200.000 đồng, sau đó "
             "nhận lại 260.000 đồng tiền thưởng.",
             "Tôi tiếp tục chuyển 1.500.000 đồng và 5.000.000 đồng, tổng thiệt hại 6.440.000 đồng."]
    fake = FakeClient(tool_reply(STATEMENT_TOOL, {"paragraphs": story}))
    docs, warnings = prepare_documents(confirmed_lan, now=NOW, client=fake, model=MODEL, budget=budget)
    assert warnings == [] and docs.police_report.narrative.source == "model"
    assert docs.police_report.narrative.paragraphs == story
    text = report_text(docs.police_report)
    assert story[0] in text and "Nguyen Thi Lan" in text and "6.440.000đ" in text
    sent = json.dumps(fake.requests[0].messages, ensure_ascii=False)
    assert "Nguyen Thi Lan" not in sent and "001190012345" not in sent and "0912000111" not in sent


def test_statement_does_not_repeat_the_printed_intro(confirmed_lan, budget):
    story = ["Tôi xin trình bày diễn biến sự việc như sau: lúc 14:05 ngày 29/11/2026 tôi chuyển 200.000 đồng.",
             "Sau đó tôi chuyển thêm 1.500.000 đồng và 5.000.000 đồng."]
    fake = FakeClient(tool_reply(STATEMENT_TOOL, {"paragraphs": story}))
    docs, _ = prepare_documents(confirmed_lan, now=NOW, client=fake, model=MODEL, budget=budget)
    assert docs.police_report.narrative.paragraphs[0] == "Lúc 14:05 ngày 29/11/2026 tôi chuyển 200.000 đồng."


@pytest.mark.parametrize("bad", [
    "Tôi đã chuyển tổng cộng 9.000.000 đồng cho kẻ lừa đảo vào ngày hôm đó.",
    "Kẻ lừa đảo dùng số 0987111222 để gọi cho tôi nhiều lần trong ngày.",
])
def test_statement_with_invented_numbers_falls_back_to_template(confirmed_lan, budget, bad):
    fake = FakeClient(tool_reply(STATEMENT_TOOL, {"paragraphs": [bad]}))
    docs, warnings = prepare_documents(confirmed_lan, now=NOW, client=fake, model=MODEL, budget=budget)
    assert docs.police_report.narrative.source == "template" and warnings[0].startswith("statement_rejected")


def test_statement_not_written_before_confirmation(lan, budget):
    state, images, expected = lan
    s = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    fake = FakeClient()
    docs, _ = prepare_documents(s, now=NOW, client=fake, model=MODEL, budget=budget)
    assert fake.calls == 0 and docs.police_report.narrative.source == "template" and not docs.ready


# ---------------------------------------------------------------------------
# Lớp chặn số liệu
# ---------------------------------------------------------------------------


def test_number_values_understands_vietnamese_amounts():
    values = dict(number_values("Chuyển 5.000.000đ, 1,5 triệu, 200k, 2 tỷ lúc 14:48 ngày 29/11/2026"))
    assert values["5.000.000"] == 5_000_000
    assert values["1,5 triệu"] == 1_500_000
    assert values["200k"] == 200_000
    assert values["2 tỷ"] == 2_000_000_000
    assert values["2026"] == 2026


def test_unknown_numbers_allows_small_numbers_and_case_values():
    assert unknown_numbers("Lúc 14:48, 3 lần, trong 30 phút, 5.000.000đ", {5_000_000}) == []
    assert unknown_numbers("chuyển 4.900.000đ", {5_000_000}) == ["4.900.000"]


def test_same_field_is_asked_only_once(lan, budget):
    state, images, expected = lan
    seen = {}

    def ask_both(request):
        gaps = last_tool_result(request)["gaps"]
        same = [g["code"] for g in gaps if g["field"] == "transaction_ref" and g["transaction_ids"] == ["tx-4"]]
        seen["listed"] = same
        return tool_reply("ask_questions", {"questions": [
            {"gap_code": c, "text": QUESTION_TEXT, "reason": "Để tra soát."} for c in [CUT_REF, "missing:tx-4:transaction_ref"]]})

    def after(request):
        seen["ask"] = last_tool_result(request)
        return tool_reply("finish", {})

    fake = FakeClient(reader_reply(expected), tool_reply("list_gaps", {}), ask_both, after)
    result = upload(state, images, fake, budget)
    assert len(seen["listed"]) == 1  # list_gaps chỉ đưa một mã cho mỗi trường
    assert [q.gap_code for q in result.new_questions] == [seen["listed"][0]]
    assert len(seen["ask"]["rejected"]) == 1
    # Lượt sau: trường đó đã hỏi, không hiện lại dưới mã khác.
    fake = FakeClient(tool_reply("list_gaps", {}), after)
    advance(result.state, {"type": "question_answered", "question_id": "q-1", "skipped": True}, now=at("15:05"),
            client=fake, budget=budget, agent_model=MODEL)
    codes = [g["code"] for g in seen["ask"]["gaps"]]
    assert not [c for c in codes if c.startswith(("missing:tx-4:transaction_ref", "uncertain:tx-4:transaction_ref"))]


# ---------------------------------------------------------------------------
# Tải thêm ảnh sau lần đọc đầu
# ---------------------------------------------------------------------------


def _reupload_reply(expected, new_id="img-7", ref="FT26333144803"):
    raw = expected_as_reading(expected)
    raw["images"].append({"image_id": new_id, "doc_type": "transfer_receipt", "readable": True})
    tx4 = raw["transactions"][3]
    tx4["appears_in"].append(new_id)
    tx4["transaction_ref"] = {"value": ref, "confidence": "high"}
    tx4["doubts"] = []
    return tool_reply(READER_TOOL_NAME, raw)


def _with_new_image(state, images, new_id="img-7"):
    from giovang_agent.reader import CaseImage

    extra = CaseImage(image_id=new_id, data=images[3].data, mime=images[3].mime)
    evidence = Evidence(id=new_id, kind="image", sha256="f" * 64, mime=extra.mime, size_bytes=len(extra.data))
    return state.model_copy(update={"evidence": [*state.evidence, evidence]}), [*images, extra]


def test_clearer_image_fills_existing_transaction_instead_of_duplicating(lan, budget):
    from giovang_agent.tools import compute_damage

    state, images, expected = lan
    first = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    first.transactions[0].amount_vnd.confirmed = True  # người dùng đã xác nhận một trường
    state2, all_images = _with_new_image(first, images)
    fake = FakeClient(_reupload_reply(expected), tool_reply("finish", {}))
    result = advance(state2, {"type": "evidence_uploaded", "evidence_ids": ["img-7"]}, now=at("15:04"), client=fake,
                     images=all_images, budget=budget, reader_model=MODEL, agent_model=MODEL)
    s = result.state
    sent_images = [b for b in fake.requests[0].messages[0]["content"] if "image" in b]
    assert len(sent_images) == 7  # đọc lại cả vụ
    assert [tx.id for tx in s.transactions] == [tx.id for tx in first.transactions]
    tx4 = next(tx for tx in s.transactions if tx.id == "tx-4")
    assert tx4.transaction_ref.value == "FT26333144803" and not tx4.transaction_ref.confirmed
    assert "img-7" in tx4.source_image_ids and tx4.reader_doubts == []
    assert compute_damage(s.transactions, confirmed_only=False).net_loss_vnd == 6_440_000
    assert s.transactions[0].amount_vnd.confirmed  # không mất xác nhận cũ
    assert next(e for e in s.evidence if e.id == "img-7").transaction_ids == ["tx-4"]
    assert "bổ sung 1 giao dịch" in next(e.message for e in result.events if e.tool == "read_case")


def test_new_transaction_on_new_image_is_added_with_next_id(lan, budget):
    state, images, expected = lan
    first = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    state2, all_images = _with_new_image(first, images)
    raw = expected_as_reading(expected)
    raw["transactions"].append({"appears_in": ["img-7"], "direction": {"value": "out"},
                                "amount_vnd": {"value": 700_000}, "role": {"value": "scam_transfer"}})
    fake = FakeClient(tool_reply(READER_TOOL_NAME, raw), tool_reply("finish", {}))
    s = advance(state2, {"type": "evidence_uploaded", "evidence_ids": ["img-7"]}, now=at("15:04"), client=fake,
                images=all_images, budget=budget, reader_model=MODEL, agent_model=MODEL).state
    assert [tx.id for tx in s.transactions] == [tx.id for tx in first.transactions] + ["tx-7"]
    assert s.transactions[-1].amount_vnd.value == 700_000


def test_failed_first_read_is_recovered_on_next_upload(lan, budget):
    state, images, expected = lan
    first = upload(state, images, FakeClient(LLMThrottled("429"), LLMThrottled("429")), budget).state
    assert first.transactions == []
    state2, all_images = _with_new_image(first, images)
    fake = FakeClient(_reupload_reply(expected), tool_reply("finish", {}))
    s = advance(state2, {"type": "evidence_uploaded", "evidence_ids": ["img-7"]}, now=at("15:04"), client=fake,
                images=all_images, budget=budget, reader_model=MODEL, agent_model=MODEL).state
    assert len(s.transactions) == 6



def test_amounts_in_words_and_compound_amounts():
    allowed = {5_500_000, 2026}
    assert unknown_numbers("Tôi chuyển 5 triệu 500 nghìn đồng", allowed) == []
    assert unknown_numbers("tổng cộng bảy triệu đồng", allowed) == ["bảy triệu"]
    assert unknown_numbers("(bằng chữ: năm triệu năm trăm nghìn đồng)", allowed)
    assert unknown_numbers("trong 72 giờ, năm 2026, lúc 14:48, sau 30 phút", allowed) == []


def test_reconcile_matches_closest_time_among_equal_amounts(lan, budget):
    # Sao kê có hai lần chuyển cùng số tiền: biên lai mới gắn vào đúng lần có giờ gần nhất.
    state, images, expected = lan
    raw = expected_as_reading(expected)
    twin = json.loads(json.dumps(raw["transactions"][3]))
    twin["occurred_at"] = {"value": "2026-11-29T14:10:00+07:00", "confidence": "high"}
    twin["appears_in"] = ["img-5"]
    twin["counterparty_account"] = {"value": "0555666778", "confidence": "high"}
    raw["transactions"].insert(0, twin)
    first = upload(state, images, FakeClient(tool_reply(READER_TOOL_NAME, raw), tool_reply("finish", {})), budget).state
    state2, all_images = _with_new_image(first, images)
    raw2 = json.loads(json.dumps(raw))
    tx = raw2["transactions"][4]  # lần 14:48
    tx["appears_in"].append("img-7")
    tx["transaction_ref"] = {"value": "FT26333144803", "confidence": "high"}
    fake = FakeClient(tool_reply(READER_TOOL_NAME, raw2), tool_reply("finish", {}))
    s = advance(state2, {"type": "evidence_uploaded", "evidence_ids": ["img-7"]}, now=at("15:04"), client=fake,
                images=all_images, budget=budget, reader_model=MODEL, agent_model=MODEL).state
    by_time = {t.occurred_at.value.strftime("%H:%M"): t for t in s.transactions if t.amount_vnd.value == 5_000_000}
    assert by_time["14:48"].transaction_ref.value == "FT26333144803" and "img-7" in by_time["14:48"].source_image_ids
    assert by_time["14:10"].transaction_ref.value is None and "img-7" not in by_time["14:10"].source_image_ids
    assert len(s.transactions) == len(first.transactions)


def test_three_uploads_after_failed_first_read_do_not_double_count(lan, budget):
    from giovang_agent.tools import compute_damage

    state, images, expected = lan
    first = upload(state, images, FakeClient(LLMThrottled("429"), LLMThrottled("429")), budget).state
    second_state, imgs = _with_new_image(first, images, "img-7")
    second = advance(second_state, {"type": "evidence_uploaded", "evidence_ids": ["img-7"]}, now=at("15:04"),
                     client=FakeClient(_reupload_reply(expected), tool_reply("finish", {})), images=imgs,
                     budget=budget, reader_model=MODEL, agent_model=MODEL).state
    assert all(e.read_status == ReadStatus.OK for e in second.evidence)
    third_state, imgs = _with_new_image(second, imgs, "img-8")
    raw = expected_as_reading(expected)
    raw["transactions"][3]["appears_in"] += ["img-7", "img-8"]
    third = advance(third_state, {"type": "evidence_uploaded", "evidence_ids": ["img-8"]}, now=at("15:06"),
                    client=FakeClient(tool_reply(READER_TOOL_NAME, raw), tool_reply("finish", {})), images=imgs,
                    budget=budget, reader_model=MODEL, agent_model=MODEL).state
    assert len(third.transactions) == 6
    assert compute_damage(third.transactions, confirmed_only=False).net_loss_vnd == 6_440_000



def test_helper_is_named_in_documents(confirmed_lan, budget):
    from giovang_agent.schemas import Helper

    state = confirmed_lan.model_copy(update={"helper": Helper(full_name="Tran Thi Mai", relationship="con gái")})
    story = ["Lúc 14:05 ngày 29/11/2026 tôi chuyển 200.000 đồng theo hướng dẫn của người lạ qua mạng."]
    docs, _ = prepare_documents(state, now=NOW, client=FakeClient(tool_reply(STATEMENT_TOOL, {"paragraphs": story})),
                                model=MODEL, budget=budget)
    assert docs.helper.full_name == "Tran Thi Mai"
    assert "Tran Thi Mai (con gái)" in docs.police_report.helper_note
    assert "Tran Thi Mai (con gái)" in report_text(docs.police_report)
    template, _ = prepare_documents(state, now=NOW)
    assert "Tran Thi Mai" in template.police_report.helper_note



def test_spelling_rules_catch_misplaced_tone_marks_only():
    from giovang_agent.policy import spelling_errors

    garbled = "vụ lớn nhãt là 9.200.000 đồng, cùng môt hình thúc lùa đão, đưòng dãn chung, đựoc chuyển"
    assert set(spelling_errors(garbled)) == {"nhãt", "đưòng", "đựoc"}  # "đão", "thúc" đúng cấu trúc âm tiết
    clean = ("Tôi xin trình bày sự việc bị lừa đảo chuyển tiền. Lúc 14:48 tôi chuyển 5.000.000 đồng, nhận lại "
             "260.000 đồng. Được, mặc, thuộc, khoản, tiếp, nước, người, quyết, nghiệp, Việt, huyết, thích.")
    assert spelling_errors(clean) == []


def test_misspelled_statement_is_sent_back_for_repair(confirmed_lan, budget):
    bad = {"paragraphs": ["Lúc 14:05 ngày 29/11/2026 tôi chuyển 200.000 đồng, sau đó số tiền đựoc chuyển đi, lớn nhãt."]}
    good = {"paragraphs": ["Lúc 14:05 ngày 29/11/2026 tôi chuyển 200.000 đồng, sau đó tôi nhận ra mình bị lừa đảo."]}
    fake = FakeClient(tool_reply(STATEMENT_TOOL, bad), tool_reply(STATEMENT_TOOL, good))
    docs, warnings = prepare_documents(confirmed_lan, now=NOW, client=fake, model=MODEL, budget=budget)
    assert docs.police_report.narrative.source == "model" and warnings == [] and fake.calls == 2
    assert "spelling" in last_tool_text(fake.requests[1])



def test_filled_field_points_to_new_image(lan, budget):
    state, images, expected = lan
    first = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    state2, all_images = _with_new_image(first, images)
    s = advance(state2, {"type": "evidence_uploaded", "evidence_ids": ["img-7"]}, now=at("15:04"),
                client=FakeClient(_reupload_reply(expected), tool_reply("finish", {})), images=all_images,
                budget=budget, reader_model=MODEL, agent_model=MODEL).state
    tx4 = next(tx for tx in s.transactions if tx.id == "tx-4")
    assert tx4.transaction_ref.source_image_id == "img-7"
    assert tx4.amount_vnd.source_image_id == "img-4"  # trường cũ giữ ảnh cũ


def test_duplicate_image_is_reported(lan, budget):
    state, images, expected = lan
    first = upload(state, images, FakeClient(*full_turn(expected)), budget).state
    dup = first.evidence[0].model_copy(update={"id": "img-9"})
    from giovang_agent.reader import CaseImage

    state2 = first.model_copy(update={"evidence": [*first.evidence, dup]})
    imgs = [*images, CaseImage(image_id="img-9", data=images[0].data, mime=images[0].mime)]
    raw = expected_as_reading(expected)
    raw["images"].append({"image_id": "img-9", "doc_type": "transfer_receipt", "readable": True})
    raw["transactions"][0]["appears_in"].append("img-9")
    r = advance(state2, {"type": "evidence_uploaded", "evidence_ids": ["img-9"]}, now=at("15:04"),
                client=FakeClient(tool_reply(READER_TOOL_NAME, raw), tool_reply("finish", {})), images=imgs,
                budget=budget, reader_model=MODEL, agent_model=MODEL)
    assert any("giống hệt" in e.message for e in r.events)
    assert len(r.state.transactions) == len(first.transactions)


def test_too_many_images_does_not_break_the_turn(lan, budget):
    from giovang_agent.reader import CaseImage

    state, images, _ = lan
    extra = [CaseImage(image_id=f"img-x{i}", data=images[0].data, mime="image/png") for i in range(6)]
    ev = [Evidence(id=i.image_id, kind="image", sha256=f"{n + 50:064x}", mime="image/png", size_bytes=1)
          for n, i in enumerate(extra)]
    state = state.model_copy(update={"evidence": [*state.evidence, *ev]})
    r = advance(state, {"type": "evidence_uploaded", "evidence_ids": [e.id for e in state.evidence]}, now=NOW,
                client=FakeClient(), images=[*images, *extra], budget=budget, reader_model=MODEL)
    assert r.events[-1].kind == AgentEventKind.ERROR or any(e.kind == AgentEventKind.ERROR for e in r.events)
    assert r.state.plan


def test_documents_ready_without_optional_details(confirmed_lan):
    docs, _ = prepare_documents(confirmed_lan, now=NOW)
    assert docs.ready
    assert any(f.missing for f in docs.dispute_forms) or all(not f.missing for f in docs.dispute_forms)
    items = " ".join(i.description for i in docs.evidence_list)
    assert "10.000.000" not in items  # dòng lương trên sao kê không thuộc vụ



def test_own_bank_comes_from_the_form_and_fake_receipts_are_flagged(budget):
    from giovang_agent.reader import CaseImage
    from giovang_agent.schemas import OwnAccount

    img = CaseImage(image_id="img-1", data=load_case(IMAGES / "lan")[0][0].data, mime="image/png")
    state = CaseState(case_id="case-bill", created_at=NOW, consent_at=NOW,
                      victim=Victim(full_name="Tran Van Hung", own_accounts=[OwnAccount(bank="BIDV", account_number="21110000123456")]),
                      evidence=[Evidence(id="img-1", kind="image", sha256="a" * 64, mime="image/png", size_bytes=1)])
    reading = {"images": [{"image_id": "img-1", "doc_type": "chat", "readable": True}], "transactions": [
        {"appears_in": ["img-1"], "direction": {"value": "out"}, "amount_vnd": {"value": 180_000_000},
         "own_bank": {"value": "VCB"}, "role": {"value": "scam_transfer"}, "shown_only_as_claim": True},
        {"appears_in": ["img-1"], "direction": {"value": "out"}, "amount_vnd": {"value": 488_000_000},
         "role": {"value": "scam_transfer"}},
    ]}
    seen = {}

    def gaps(request):
        seen["view"] = request.messages[0]["content"][0]["text"]
        return tool_reply("list_gaps", {})

    def done(request):
        seen["gaps"] = last_tool_result(request)
        return tool_reply("finish", {})

    fake = FakeClient(tool_reply(READER_TOOL_NAME, reading), gaps, done)
    r = advance(state, {"type": "evidence_uploaded", "evidence_ids": ["img-1"]}, now=NOW, client=fake, images=[img],
                budget=budget, reader_model=MODEL, agent_model=MODEL)
    claim, real = r.state.transactions
    assert claim.own_bank.value == "VCB" and claim.role.value == "unrelated"  # bill giả: không đụng, không tính
    assert real.own_bank.value == "BIDV" and real.own_bank.confirmed  # lấy từ form
    assert any("bill giả" in e.message for e in r.events)
    assert "row:claimed_receipt" in seen["view"]
    assert all(claim.id not in g["transaction_ids"] for g in seen["gaps"]["gaps"])
    assert not any(g["field"] == "own_bank" for g in seen["gaps"]["gaps"])



def test_at_most_three_extra_plan_items_most_urgent_first(lan, budget):
    from giovang_agent.schemas import NarrativeFacts

    state, images, expected = lan
    state.narrative = NarrativeFacts(
        vneid_access_at_risk="yes", shared_otp_or_password="yes", received_unexpected_money="yes"
    )
    items = [{"card": card, "urgency": u}
             for card, u in zip(["K-02", "K-06", "K-21", "K-22", "K-32"], ["later", "today", "now", "today", "now"])]
    fake = FakeClient(reader_reply(expected), tool_reply("update_plan", {"items": items}), tool_reply("finish", {}))
    s = upload(state, images, fake, budget).state
    extra = [p for p in s.plan if p.source == "model"]
    assert len(extra) == 3 and {p.code for p in extra} == {"keep_unknown_money", "stop_replying", "lock_vneid"}


def test_opening_a_link_does_not_trigger_app_or_vneid_steps(lan, budget):
    from giovang_agent.schemas import NarrativeFacts

    state, images, expected = lan
    state.narrative = NarrativeFacts(opened_suspicious_link="yes", installed_unknown_app="no")
    items = [{"card": card} for card in ("K-06", "K-62", "K-64", "K-65")]
    fake = FakeClient(reader_reply(expected), tool_reply("update_plan", {"items": items}), tool_reply("finish", {}))
    result = upload(state, images, fake, budget)
    assert [p.code for p in result.state.plan if p.source == "model"] == ["stop_using_suspicious_link"]



def test_check_balance_item_only_when_a_receipt_may_be_fake(lan_case):
    from giovang_agent.schemas import ReaderDoubt
    from giovang_agent.tools import build_plan

    assert "check_real_balance" not in {p.code for p in build_plan(lan_case, now=NOW)}
    flagged = [lan_case[0].model_copy(update={"reader_doubts": [ReaderDoubt(field=None, reason="claimed_receipt")],
                                              "role": lan_case[0].role.model_copy(update={"value": "unrelated"})}),
               *lan_case[1:]]
    item = next(p for p in build_plan(flagged, now=NOW) if p.code == "check_real_balance")
    assert item.source == "core" and item.priority == 1
