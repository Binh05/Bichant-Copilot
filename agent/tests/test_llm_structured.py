"""structured_call với FakeClient: dạng yêu cầu, vòng sửa, parse riêng, ngân sách."""

import json

import pytest
from pydantic import BaseModel

from giovang_agent.llm import (
    Budget,
    BudgetExceeded,
    FakeClient,
    LLMConfigError,
    LLMThrottled,
    StructuredOutputError,
    inline_refs,
    structured_call,
    text_reply,
    tool_input_schema,
    tool_reply,
)
from giovang_agent.llm import content as c
from giovang_agent.schemas import CaseReading, MessageVerdict, PlanDraft, RiskLevel
from giovang_agent.tools import parse_case_reading

PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x02" * 32
TOOL = "submit_verdict"
VALID = {"risk": "high", "categories": ["withdrawal_fee"], "signals": ["asks_fee_before_payout"], "advice": "Đừng chuyển."}


@pytest.fixture(autouse=True)
def model_ids(monkeypatch):
    monkeypatch.setenv("GIOVANG_MODEL_ID_CLAUDE_SONNET_4_6", "test.sonnet")
    monkeypatch.setenv("GIOVANG_MODEL_ID_KIMI_K3", "test.gpt")


@pytest.fixture
def budget(tmp_path) -> Budget:
    return Budget(daily_usd=1.0, max_calls_per_case=20, log_path=tmp_path / "usage.jsonl")


def call(fake, budget, **overrides):
    kwargs = dict(
        model="claude-sonnet-4.6",
        system=c.system("Bạn phân loại tin nhắn.", c.cache_point()),
        messages=[c.user("Tin nhắn trong ảnh:", c.image(PNG), c.image(JPEG), c.cache_point())],
        schema=MessageVerdict,
        tool_name=TOOL,
        tool_description="Trả kết quả phân loại.",
        max_tokens=800,
        case_id="case-1",
        purpose="checker",
        budget=budget,
        temperature=0.0,
    )
    kwargs.update(overrides)
    return structured_call(fake, **kwargs)


def test_request_forces_tool_with_inlined_schema_and_images(budget):
    fake = FakeClient(tool_reply(TOOL, VALID))
    result = call(fake, budget)

    assert result.value == MessageVerdict.model_validate(VALID)
    api = fake.last_request.to_api()
    assert api["modelId"] == "test.sonnet"
    assert api["inferenceConfig"] == {"maxTokens": 800, "temperature": 0.0}
    assert api["system"] == [{"text": "Bạn phân loại tin nhắn."}, {"cachePoint": {"type": "default"}}]
    spec = api["toolConfig"]["tools"][0]["toolSpec"]
    assert spec["name"] == TOOL and spec["description"]
    assert spec["inputSchema"]["json"] == tool_input_schema(MessageVerdict)
    assert api["toolConfig"]["toolChoice"] == {"tool": {"name": TOOL}}
    content = api["messages"][0]["content"]
    assert content[1] == {"image": {"format": "png", "source": {"bytes": PNG}}}
    assert content[2] == {"image": {"format": "jpeg", "source": {"bytes": JPEG}}}
    assert content[3] == {"cachePoint": {"type": "default"}}


def test_model_without_specific_choice_or_cache(budget):
    fake = FakeClient(tool_reply(TOOL, {"risk": "nope"}), tool_reply(TOOL, VALID))
    call(fake, budget, model="kimi-k3")
    first = fake.requests[0].to_api()
    assert first["toolConfig"]["toolChoice"] == {"any": {}}
    assert not any("cachePoint" in b for b in first["system"])
    assert not any("cachePoint" in b for m in first["messages"] for b in m["content"])
    result_block = fake.requests[1].messages[2]["content"][0]["toolResult"]
    assert "status" not in result_block  # chỉ Claude và Nova nhận `status`
    assert result_block["content"][0]["text"].startswith("ERROR: ")


def test_reasoning_off_keeps_forced_tool_and_temperature(budget):
    fake = FakeClient(tool_reply(TOOL, VALID))
    call(fake, budget, effort="off")
    api = fake.last_request.to_api()
    assert api["toolConfig"]["toolChoice"] == {"tool": {"name": TOOL}}
    assert api["additionalModelRequestFields"] == {"thinking": {"type": "disabled"}}
    assert api["inferenceConfig"]["temperature"] == 0.0


def test_claude_thinking_switches_to_auto_tool_choice(budget):
    """Claude không nhận ép gọi một công cụ khi đang suy luận; cũng không nhận nhiệt độ tùy chọn."""
    fake = FakeClient(tool_reply(TOOL, VALID))
    call(fake, budget, effort="medium")
    api = fake.last_request.to_api()
    assert api["toolConfig"]["toolChoice"] == {"auto": {}}
    assert api["additionalModelRequestFields"] == {"thinking": {"type": "adaptive"}, "output_config": {"effort": "medium"}}
    assert "temperature" not in api["inferenceConfig"]


def test_kimi_always_sets_effort_and_drops_old_reasoning(budget, monkeypatch):
    monkeypatch.setenv("GIOVANG_MODEL_ID_KIMI_K3", "test.kimi")
    first = tool_reply(TOOL, {"risk": "nope"})
    first = first.model_copy(update={"content": [{"reasoningContent": {"reasoningText": {"text": "..."}}}, *first.content]})
    fake = FakeClient(first, tool_reply(TOOL, VALID))
    call(fake, budget, model="kimi-k3", max_tokens=8)
    api = [r.to_api() for r in fake.requests]
    assert api[0]["additionalModelRequestFields"] == {"reasoning_effort": "none"}
    assert api[0]["inferenceConfig"]["maxTokens"] == 16  # Kimi đòi tối thiểu 16
    assistant_turn = api[1]["messages"][1]
    assert assistant_turn["role"] == "assistant"
    assert not any("reasoningContent" in b for b in assistant_turn["content"])


def test_repair_loop_sends_errors_back(budget):
    fake = FakeClient(
        tool_reply(TOOL, {"risk": "extreme", "categories": ["x"]}, tool_use_id="tu-1", input_tokens=1000, output_tokens=100),
        tool_reply(TOOL, VALID, tool_use_id="tu-2", input_tokens=1200, output_tokens=100),
    )
    result = call(fake, budget)

    assert result.value.risk is RiskLevel.HIGH
    assert result.attempts == 2
    assert len(result.errors) == 1 and any(e.startswith("risk:") for e in result.errors[0])
    second = fake.requests[1].messages
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert second[1]["content"][0]["toolUse"]["toolUseId"] == "tu-1"
    tool_result = second[2]["content"][0]["toolResult"]
    assert tool_result["toolUseId"] == "tu-1" and tool_result["status"] == "error"
    assert "risk" in tool_result["content"][0]["text"] and "extreme" not in tool_result["content"][0]["text"]
    # Hai lần gọi đều được tính tiền và ghi log.
    expected = (1000 * 3 + 100 * 15 + 1200 * 3 + 100 * 15) / 1e6  # Sonnet 4.6: 3 / 15 USD
    assert result.cost_usd == pytest.approx(expected)
    assert budget.spent_today() == pytest.approx(expected)
    assert len(budget.log_path.read_text(encoding="utf-8").splitlines()) == 2


def test_repairs_exhausted(budget):
    fake = FakeClient(tool_reply(TOOL, {"risk": 1}), tool_reply(TOOL, {"risk": 2}))
    with pytest.raises(StructuredOutputError) as info:
        call(fake, budget, repair_attempts=1)
    assert len(info.value.calls) == 2 and len(info.value.errors) == 2
    assert fake.remaining == 0


def test_no_repair_when_attempts_zero(budget):
    fake = FakeClient(tool_reply(TOOL, {}))
    with pytest.raises(StructuredOutputError):
        call(fake, budget, repair_attempts=0)
    assert fake.calls == 1


def test_text_answer_is_asked_to_use_the_tool(budget):
    fake = FakeClient(text_reply("Đây là lừa đảo."), tool_reply(TOOL, VALID))
    assert call(fake, budget).value.risk is RiskLevel.HIGH
    assert fake.requests[1].messages[2]["content"] == [{"text": f"Answer only by calling the tool {TOOL}."}]


def test_truncated_output_is_retried_once_with_same_request(budget):
    cut = tool_reply(TOOL, {"risk": "hi"}, stop_reason="max_tokens")
    fake = FakeClient(cut, tool_reply(TOOL, VALID))
    assert call(fake, budget).value.risk is RiskLevel.HIGH
    assert fake.calls == 2 and fake.requests[0].messages == fake.requests[1].messages
    fake = FakeClient(cut, cut, tool_reply(TOOL, VALID))
    with pytest.raises(StructuredOutputError):
        call(fake, budget)
    assert fake.calls == 2


def test_parse_override_is_used_instead_of_schema(budget):
    raw = {
        "images": [{"image_id": "img-1", "doc_type": "transfer_receipt", "readable": True}],
        "transactions": [
            {"appears_in": ["img-1"], "amount_vnd": {"value": "năm triệu", "confidence": "high"},
             "direction": {"value": "out", "confidence": "high"}}
        ],
    }
    fake = FakeClient(tool_reply("submit_reading", raw))
    result = call(
        fake,
        budget,
        schema=CaseReading,
        tool_name="submit_reading",
        purpose="reader",
        parse=lambda data: parse_case_reading(data, image_ids=["img-1"]),
    )
    # Bộ đọc lỏng chỉ làm rỗng trường sai, không cần gọi lại.
    assert fake.calls == 1
    assert result.value.warnings == ["transactions[0].amount_vnd"]
    assert result.value.reading.transactions[0].amount_vnd.value is None
    assert fake.last_request.tool_config["tools"][0]["toolSpec"]["inputSchema"]["json"] == tool_input_schema(CaseReading)


def test_parse_raising_value_error_triggers_repair(budget):
    def strict_parse(data):
        if data.get("risk") != "low":
            raise ValueError("risk must be low for this test")
        return data["risk"]

    fake = FakeClient(tool_reply(TOOL, VALID), tool_reply(TOOL, {"risk": "low"}))
    assert call(fake, budget, parse=strict_parse).value == "low"
    assert "risk must be low" in fake.requests[1].messages[2]["content"][0]["toolResult"]["content"][0]["text"]


def test_budget_exceeded_before_any_request(tmp_path):
    fake = FakeClient(tool_reply(TOOL, VALID))
    with pytest.raises(BudgetExceeded):
        call(fake, Budget(daily_usd=0, log_path=tmp_path / "u.jsonl"))
    assert fake.calls == 0


def test_case_cap_stops_repair_loop(tmp_path):
    budget = Budget(daily_usd=1, max_calls_per_case=1, log_path=tmp_path / "u.jsonl")
    fake = FakeClient(tool_reply(TOOL, {"risk": "bad"}), tool_reply(TOOL, VALID))
    with pytest.raises(BudgetExceeded):
        call(fake, budget)
    assert fake.calls == 1


def test_client_error_is_logged_and_raised_after_one_retry(budget):
    fake = FakeClient(LLMThrottled("429"), LLMThrottled("429"))
    with pytest.raises(LLMThrottled):
        call(fake, budget)
    rows = [json.loads(r) for r in budget.log_path.read_text(encoding="utf-8").splitlines()]
    assert [(r["outcome"], r["cost_usd"]) for r in rows] == [("throttled", 0.0)] * 2
    assert budget.calls_for_case("case-1") == 2


def test_transient_error_then_success_returns_result(budget):
    from giovang_agent.llm import LLMAccessDenied

    fake = FakeClient(LLMThrottled("429"), tool_reply(TOOL, VALID))
    assert call(fake, budget).value is not None and fake.calls == 2
    fake = FakeClient(LLMAccessDenied("no"))
    with pytest.raises(LLMAccessDenied):
        call(fake, budget)
    assert fake.calls == 1  # lỗi quyền không gọi lại


def test_missing_model_id_fails_before_call(budget, monkeypatch):
    monkeypatch.delenv("GIOVANG_MODEL_ID_CLAUDE_SONNET_4_6")
    fake = FakeClient()
    with pytest.raises(LLMConfigError):
        call(fake, budget)
    assert fake.calls == 0


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_case_reading_schema_is_inlined():
    assert "$defs" in CaseReading.model_json_schema()
    schema = tool_input_schema(CaseReading)
    dumped = json.dumps(schema)
    assert "$ref" not in dumped and "$defs" not in dumped
    assert not any(isinstance(n.get("title"), str) for n in _walk(schema))
    tx = schema["properties"]["transactions"]["items"]["properties"]
    assert {"type": "integer", "exclusiveMinimum": 0, "maximum": 100_000_000_000} in tx["amount_vnd"]["properties"]["value"]["anyOf"]
    assert tx["role"]["properties"]["value"]["anyOf"][0]["enum"] == [
        "scam_transfer", "bait_received", "unrelated", "duplicate", "unclear"
    ]
    assert schema["properties"]["contacts"]["items"]["required"] == ["kind", "value"]


def test_property_named_title_is_kept():
    class Item(BaseModel):
        title: str
        detail: str = ""

    class Draft(BaseModel):
        items: list[Item]

    item = tool_input_schema(Draft)["properties"]["items"]["items"]
    assert "title" in item["properties"] and "title" in item["required"]


def test_recursive_schema_is_rejected():
    class Node(BaseModel):
        children: list["Node"] = []

    with pytest.raises(ValueError):
        inline_refs(Node.model_json_schema())


def test_ref_siblings_are_kept():
    schema = {"type": "object", "properties": {"a": {"$ref": "#/$defs/A", "description": "d"}}, "$defs": {"A": {"type": "string"}}}
    assert inline_refs(schema) == {"type": "object", "properties": {"a": {"type": "string", "description": "d"}}}
