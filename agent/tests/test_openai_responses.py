import json

import pytest

from giovang_agent.llm import (
    Budget,
    ConverseRequest,
    FakeClient,
    LLMAccessDenied,
    LLMConfigError,
    LLMThrottled,
    LLMUnavailable,
    LLMValidationError,
    OpenAIResponsesClient,
    RoutingClient,
    content as c,
    get_model,
    structured_call,
    tool_reply,
)
from giovang_agent.llm.openai_responses import DEFAULT_READ_TIMEOUT_S, OUTPUT_BLOCK, build_body, parse_response
from giovang_agent.llm.structured import build_request
from giovang_agent.schemas import MessageVerdict

PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 32
TOOL = "submit_verdict"
VALID = {"risk": "high", "categories": ["withdrawal_fee"], "signals": [], "advice": "Đừng chuyển."}
KEY = "sk-test-secret-123"
MODEL = "gpt-6.1-terra"
TOOLS = [{"toolSpec": {"name": TOOL, "description": "d", "inputSchema": {"json": {"type": "object"}}}}]


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def post(self, url, headers, body):
        self.requests.append((url, headers, json.loads(body)))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        status, payload = item
        return status, json.dumps(payload).encode("utf-8")


def reasoning_item(rid="rs_1"):
    return {"type": "reasoning", "id": rid, "summary": [], "encrypted_content": "gAAAA-opaque"}


def call_item(arguments, call_id="call_1", name=TOOL):
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {"type": "function_call", "id": f"fc_{call_id}", "call_id": call_id, "name": name,
            "arguments": raw, "status": "completed"}


def message_item(text, mid="msg_1"):
    return {"type": "message", "id": mid, "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def response(*output, status="completed", usage=None, **extra):
    return {"id": "resp_1", "object": "response", "status": status, "error": None, "incomplete_details": None,
            "output": list(output),
            "usage": usage or {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                               "output_tokens": 20, "output_tokens_details": {"reasoning_tokens": 5}},
            **extra}


def ok(*output, **kw):
    return 200, response(*output, **kw)


@pytest.fixture(autouse=True)
def model_id(monkeypatch):
    monkeypatch.setenv("GIOVANG_MODEL_ID_GPT_6_1_TERRA", "gpt-6.1-terra")


def request_for(effort="medium", choice=None, **kw):
    return build_request(
        get_model(MODEL), system=c.system("Phân loại tin.", c.cache_point()),
        messages=[c.user("Ảnh:", c.image(PNG), "Tin nhắn")], max_tokens=500, temperature=0.0,
        tool_config={"tools": TOOLS, "toolChoice": choice or {"tool": {"name": TOOL}}}, effort=effort, **kw)


# ---------------------------------------------------------------------------
# Yêu cầu
# ---------------------------------------------------------------------------


def test_request_is_translated_to_responses_body():
    body = build_body(request_for("medium"))
    assert body["model"] == "gpt-6.1-terra"
    assert "instructions" not in body and "messages" not in body
    assert body["input"][0] == {"role": "developer", "content": [{"type": "input_text", "text": "Phân loại tin."}]}
    user = body["input"][1]
    assert user["role"] == "user"
    assert user["content"][0] == {"type": "input_text", "text": "Ảnh:"}
    image = user["content"][1]
    assert image["type"] == "input_image" and image["detail"] == "high"
    assert image["image_url"].startswith("data:image/png;base64,")
    assert user["content"][2] == {"type": "input_text", "text": "Tin nhắn"}
    assert body["tools"] == [{"type": "function", "name": TOOL, "description": "d",
                              "parameters": {"type": "object"}, "strict": False}]
    assert body["tool_choice"] == {"type": "function", "name": TOOL}
    assert body["reasoning"] == {"effort": "medium"}
    assert "reasoning_effort" not in body
    assert "temperature" not in body  # Terra: accepts_temperature=False
    assert body["max_output_tokens"] == 500 + 6000  # mức medium: cộng chỗ cho token suy luận
    assert body["store"] is False
    assert body["include"] == ["reasoning.encrypted_content"]


def test_reasoning_off_sends_none():
    assert build_body(request_for("off"))["reasoning"] == {"effort": "none"}


@pytest.mark.parametrize(("choice", "expected"), [
    ({"tool": {"name": TOOL}}, {"type": "function", "name": TOOL}),
    ({"any": {}}, "required"),
    ({"auto": {}}, "auto"),
])
def test_tool_choice_mapping(choice, expected):
    assert build_body(request_for(choice=choice))["tool_choice"] == expected


def test_temperature_is_sent_only_when_set():
    base = {"model_id": "m", "provider": "openai", "max_tokens": 10, "messages": [c.user("hi")]}
    assert build_body(ConverseRequest(**base, temperature=0.3))["temperature"] == 0.3
    assert "temperature" not in build_body(ConverseRequest(**base))


def test_additional_fields_pass_through_but_never_turn_on_store():
    req = ConverseRequest(model_id="m", provider="openai", max_tokens=10, messages=[c.user("hi")],
                          additional_fields={"reasoning_effort": "low", "store": True, "service_tier": "flex",
                                             "include": ["web_search_call.results"]})
    body = build_body(req)
    assert body["store"] is False and body["service_tier"] == "flex"
    assert body["reasoning"] == {"effort": "low"}
    assert body["include"] == ["web_search_call.results", "reasoning.encrypted_content"]


def test_two_turns_replay_output_items_in_order_then_tool_output():
    first_raw = response(reasoning_item(), message_item("Đang gọi công cụ."), call_item({"risk": "nope"}))
    first = parse_response(first_raw, latency_ms=5)
    assert first.stop_reason == "tool_use"
    req = ConverseRequest(model_id="m", provider="openai", max_tokens=10, system=c.system("s"), messages=[
        c.user("hỏi"), first.as_message(),
        {"role": "user", "content": [c.tool_result("call_1", "sai schema"), c.text("gọi lại")]},
    ])
    items = build_body(req)["input"]
    assert items[0]["role"] == "developer"
    assert items[1]["role"] == "user"
    # Lượt assistant: đúng các mục output gốc, đúng thứ tự, không thêm mục dựng từ text/toolUse.
    assert items[2:5] == first_raw["output"]
    assert items[2]["encrypted_content"] == "gAAAA-opaque"
    assert items[5] == {"type": "function_call_output", "call_id": "call_1", "output": "sai schema"}
    assert items[6] == {"role": "user", "content": [{"type": "input_text", "text": "gọi lại"}]}
    assert len(items) == 7


def test_assistant_turn_without_raw_output_is_rebuilt():
    req = ConverseRequest(model_id="m", provider="openai", max_tokens=10, messages=[
        c.user("hỏi"),
        {"role": "assistant", "content": [c.text("Để tôi xem."),
                                          {"toolUse": {"toolUseId": "call_9", "name": TOOL, "input": {"a": 1}}},
                                          {"toolUse": {"toolUseId": "call_8", "name": TOOL, "input": "{hỏng"}}]},
        {"role": "user", "content": [c.tool_result("call_9", {"ok": True}), c.tool_result("call_8", "lỗi")]},
    ])
    items = build_body(req)["input"]
    assert items[1] == {"type": "message", "role": "assistant", "content": "Để tôi xem."}
    assert items[2] == {"type": "function_call", "call_id": "call_9", "name": TOOL, "arguments": '{"a": 1}'}
    assert items[3]["arguments"] == "{hỏng"  # chuỗi hỏng gửi lại nguyên văn, không bọc JSON thêm lần nữa
    assert items[4] == {"type": "function_call_output", "call_id": "call_9", "output": '{"ok": true}'}
    assert items[5]["call_id"] == "call_8"
    assert len(items) == 6  # lượt user chỉ có kết quả công cụ: không có tin user rỗng


# ---------------------------------------------------------------------------
# Trả lời
# ---------------------------------------------------------------------------


def test_text_response():
    raw = response(reasoning_item(), message_item("Rủi ro cao."))
    parsed = parse_response(raw, latency_ms=3)
    assert parsed.text == "Rủi ro cao."
    assert parsed.tool_uses == []
    assert parsed.stop_reason == "end_turn"
    assert parsed.content[-1] == {OUTPUT_BLOCK: raw["output"]}
    assert sum(OUTPUT_BLOCK in b for b in parsed.content) == 1


def test_refusal_becomes_text():
    item = {"type": "message", "id": "m", "role": "assistant", "status": "completed",
            "content": [{"type": "refusal", "refusal": "Không thể giúp."}]}
    assert parse_response(response(item), latency_ms=1).text == "Không thể giúp."


def test_function_call_with_valid_and_broken_json():
    parsed = parse_response(response(call_item(VALID, "call_a"), call_item("{not json", "call_b")), latency_ms=1)
    uses = parsed.tool_uses
    assert [u.tool_use_id for u in uses] == ["call_a", "call_b"]
    assert uses[0].input == VALID
    assert uses[1].input == "{not json"  # giữ chuỗi gốc để lớp trên yêu cầu model sửa
    assert parsed.stop_reason == "tool_use"


def test_incomplete_max_output_tokens_is_max_tokens():
    raw = response(reasoning_item(), status="incomplete", incomplete_details={"reason": "max_output_tokens"})
    assert parse_response(raw, latency_ms=1).stop_reason == "max_tokens"


def test_incomplete_content_filter():
    raw = response(status="incomplete", incomplete_details={"reason": "content_filter"})
    assert parse_response(raw, latency_ms=1).stop_reason == "content_filtered"


def test_failed_response_raises_with_code_only():
    raw = response(status="failed", error={"code": "server_error", "message": "nạn nhân Lan 0987654321"})
    with pytest.raises(LLMUnavailable) as err:
        parse_response(raw, latency_ms=1)
    assert "server_error" in str(err.value) and "0987654321" not in str(err.value)
    assert err.value.aws_code == "server_error"


def test_usage_with_cached_and_written_tokens():
    usage = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 500},
             "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 30}}
    u = parse_response(response(message_item("x"), usage=usage), latency_ms=1).usage
    # Theo quy ước Bedrock, input không gồm token đọc hay ghi cache; output đã gồm token suy luận.
    assert (u.input_tokens, u.cache_read_input_tokens, u.cache_write_input_tokens, u.output_tokens) == (100, 400, 500, 50)


def test_usage_without_cache_write_field_counts_uncached_input_as_written():
    usage = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 400}, "output_tokens": 10}
    u = parse_response(response(message_item("x"), usage=usage), latency_ms=1).usage
    assert (u.input_tokens, u.cache_read_input_tokens, u.cache_write_input_tokens) == (0, 400, 600)


def test_usage_12h_writes_count_double():
    usage = {"input_tokens": 1000, "output_tokens": 10,
             "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 700,
                                      "cache_write_tokens_details": {"ttl_30m_tokens": 300, "ttl_12h_tokens": 400}}}
    u = parse_response(response(message_item("x"), usage=usage), latency_ms=1).usage
    # 300 x 1,25 + 400 x 2,5 = (300 + 2 x 400) x 1,25
    assert (u.input_tokens, u.cache_write_input_tokens) == (300, 1100)


def test_response_without_output_is_unavailable():
    with pytest.raises(LLMUnavailable):
        parse_response({"status": "completed"}, latency_ms=1)


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


def test_client_posts_to_responses_with_key_only_in_header():
    transport = FakeTransport(ok(message_item("x")))
    OpenAIResponsesClient(api_key=KEY, transport=transport).converse(request_for())
    url, headers, body = transport.requests[0]
    assert url == "https://api.openai.com/v1/responses"
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in json.dumps(body)


@pytest.mark.parametrize(("status", "error"), [(401, LLMAccessDenied), (429, LLMThrottled), (400, LLMValidationError)])
def test_http_errors_are_translated_without_key(status, error):
    payload = {"error": {"message": f"Incorrect API key provided: {KEY}", "type": "invalid_request_error", "code": "x"}}
    client = OpenAIResponsesClient(api_key=KEY, transport=FakeTransport((status, payload)))
    with pytest.raises(error) as err:
        client.converse(request_for())
    assert err.value.aws_code == str(status)
    if status != 400:
        assert KEY not in str(err.value)


def test_400_error_message_is_truncated(monkeypatch):
    # `translate_http_error` giữ tối đa 160 ký tự thông báo cho lỗi 400 (để biết sai tham số nào).
    payload = {"error": {"message": "Unsupported parameter: 'temperature'" + "x" * 500, "type": "invalid_request_error"}}
    client = OpenAIResponsesClient(api_key=KEY, transport=FakeTransport((400, payload)))
    with pytest.raises(LLMValidationError) as err:
        client.converse(request_for())
    assert "temperature" in str(err.value) and len(str(err.value)) < 300


def test_failed_status_over_http_200_is_unavailable():
    raw = response(status="failed", error={"code": "rate_limit_exceeded", "message": "m"})
    client = OpenAIResponsesClient(api_key=KEY, transport=FakeTransport((200, raw)))
    with pytest.raises(LLMUnavailable):
        client.converse(request_for())


def test_client_requires_key_and_https(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(LLMConfigError):
        OpenAIResponsesClient(transport=FakeTransport())
    with pytest.raises(LLMConfigError) as err:
        OpenAIResponsesClient(api_key=KEY, base_url="http://api.openai.com/v1", transport=FakeTransport())
    assert KEY not in str(err.value)
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    OpenAIResponsesClient(transport=FakeTransport())  # khóa từ biến môi trường


def test_default_read_timeout_is_180s():
    assert DEFAULT_READ_TIMEOUT_S == 180.0


def test_missing_openai_key_does_not_break_bedrock(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    router = RoutingClient(bedrock=FakeClient(tool_reply(TOOL, VALID)))
    router.converse(ConverseRequest(model_id="x", messages=[c.user("hi")], max_tokens=5))
    with pytest.raises(LLMConfigError):
        router.converse(request_for())


def test_structured_call_through_routing_client_with_repair(tmp_path):
    usage = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 500},
             "output_tokens": 50}
    transport = FakeTransport(
        ok(reasoning_item("rs_1"), call_item({"risk": "extreme"}, "call_1"), usage=usage),
        ok(reasoning_item("rs_2"), call_item(VALID, "call_2"), usage=usage),
    )
    bedrock = FakeClient()
    router = RoutingClient(bedrock=bedrock, openai=OpenAIResponsesClient(api_key="test", transport=transport))
    budget = Budget(daily_usd=1.0, log_path=tmp_path / "u.jsonl")
    result = structured_call(
        router, model=MODEL, system="s", messages=[c.user("tin nhắn")], schema=MessageVerdict,
        tool_name=TOOL, tool_description="d", max_tokens=300, case_id="case-1", purpose="checker",
        budget=budget, effort="low", temperature=0.0)
    assert result.value.risk == "high" and result.attempts == 2
    assert bedrock.calls == 0
    first, second = transport.requests[0][2], transport.requests[1][2]
    assert first["model"] == "gpt-6.1-terra"
    assert first["tool_choice"] == {"type": "function", "name": TOOL}
    assert first["reasoning"] == {"effort": "low"} and "temperature" not in first
    assert first["tools"][0]["strict"] is False
    # Lượt sửa: gửi lại reasoning + function_call gốc rồi kết quả lỗi của call_1.
    assert [i.get("type") for i in second["input"][2:4]] == ["reasoning", "function_call"]
    assert second["input"][2]["encrypted_content"] == "gAAAA-opaque"
    assert second["input"][4]["type"] == "function_call_output" and second["input"][4]["call_id"] == "call_1"
    assert second["input"][4]["output"].startswith("ERROR: ")
    # Mỗi lần: 100 input x 1,00 + 400 đọc cache x 0,05 + 500 ghi cache x 1,25 + 50 output x 5,00 (USD / triệu)
    assert result.cost_usd == pytest.approx(2 * (100 * 1.00 + 400 * 0.05 + 500 * 1.25 + 50 * 5.00) / 1e6)
