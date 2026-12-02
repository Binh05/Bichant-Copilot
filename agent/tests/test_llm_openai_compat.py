import json

import pytest

from giovang_agent.llm import (
    Budget,
    ConverseRequest,
    FakeClient,
    LLMAccessDenied,
    LLMConfigError,
    LLMConnectionLost,
    LLMThrottled,
    LLMTimeout,
    LLMUnavailable,
    LLMValidationError,
    OpenAICompatClient,
    RoutingClient,
    content as c,
    get_model,
    structured_call,
    tool_reply,
)
from giovang_agent.llm.openai_compat import Urllib3Transport, build_body, parse_response
from giovang_agent.llm.structured import build_request
from giovang_agent.schemas import MessageVerdict

PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 32
TOOL = "submit_verdict"
VALID = {"risk": "high", "categories": ["withdrawal_fee"], "signals": [], "advice": "Đừng chuyển."}
KEY = "secret-key-123"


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


def ok(message, *, finish="stop", usage=None):
    return 200, {"choices": [{"message": message, "finish_reason": finish}],
                 "usage": usage or {"prompt_tokens": 100, "completion_tokens": 20}}


def tool_call(arguments, call_id="call_1", name=TOOL):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


@pytest.fixture(autouse=True)
def model_id(monkeypatch, tmp_path):
    monkeypatch.setenv("GIOVANG_MODEL_ID_DEEPSEEK_V4_1_FLASH", "deepseek-ai/DeepSeek-V4.1-Flash-1017")
    monkeypatch.setenv("GIOVANG_MODEL_ID_CLAUDE_SONNET_4_6", "test.sonnet")


def request_for(effort="off", **kw):
    spec = get_model("deepseek-v4.1-flash")
    return build_request(
        spec, system=c.system("Phân loại tin."), messages=[c.user("Ảnh:", c.image(PNG), "Tin nhắn")],
        max_tokens=500, temperature=0.0,
        tool_config={"tools": [{"toolSpec": {"name": TOOL, "description": "d", "inputSchema": {"json": {"type": "object"}}}}],
                     "toolChoice": {"tool": {"name": TOOL}}},
        effort=effort, **kw)


def test_request_is_translated_to_chat_completions():
    body = build_body(request_for("medium"))
    assert body["model"] == "deepseek-ai/DeepSeek-V4.1-Flash-1017"
    assert body["messages"][0] == {"role": "system", "content": "Phân loại tin."}
    parts = body["messages"][1]["content"]
    assert parts[0] == {"type": "text", "text": "Ảnh:"}
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert body["tools"][0]["function"] == {"name": TOOL, "description": "d", "parameters": {"type": "object"}}
    assert body["tool_choice"] == {"type": "function", "function": {"name": TOOL}}
    assert body["reasoning_effort"] == "medium" and body["max_tokens"] == 500 + 6000  # chỗ cho token suy luận


def test_reasoning_off_sends_none():
    assert build_body(request_for("off"))["reasoning_effort"] == "none"


def test_tool_loop_messages_roundtrip():
    first = parse_response(ok(tool_call({"risk": "nope"}))[1], latency_ms=5)
    req = ConverseRequest(model_id="m", provider="deepinfra", max_tokens=10, messages=[
        c.user("hỏi"), first.as_message(),
        {"role": "user", "content": [c.tool_result("call_1", "sai schema"), c.text("gọi lại")]},
    ])
    messages = build_body(req)["messages"]
    assert messages[1]["tool_calls"][0]["function"]["arguments"] == '{"risk": "nope"}'
    assert messages[2] == {"role": "tool", "tool_call_id": "call_1", "content": "sai schema"}
    assert messages[3]["role"] == "user"


def test_response_usage_and_stop_reason():
    parsed = parse_response(ok(tool_call(VALID), finish="tool_calls",
                               usage={"prompt_tokens": 1000, "completion_tokens": 50,
                                      "prompt_tokens_details": {"cached_tokens": 400}})[1], latency_ms=7)
    assert parsed.stop_reason == "tool_use"
    assert parsed.tool_uses[0].input == VALID
    # input không gồm token đọc từ cache, giống quy ước của Bedrock
    assert (parsed.usage.input_tokens, parsed.usage.cache_read_input_tokens, parsed.usage.output_tokens) == (600, 400, 50)
    assert parse_response(ok({"content": "x"}, finish="length")[1], latency_ms=1).stop_reason == "max_tokens"


def test_broken_tool_arguments_are_kept_for_repair():
    message = {"role": "assistant", "tool_calls": [{"id": "c", "function": {"name": TOOL, "arguments": "{not json"}}]}
    assert parse_response(ok(message)[1], latency_ms=1).tool_uses[0].input == "{not json"


def test_structured_call_end_to_end_with_repair(tmp_path):
    transport = FakeTransport(ok(tool_call({"risk": "extreme"}, "call_1")), ok(tool_call(VALID, "call_2")))
    client = OpenAICompatClient(api_key=KEY, transport=transport)
    budget = Budget(daily_usd=1.0, log_path=tmp_path / "u.jsonl")
    result = structured_call(
        client, model="deepseek-v4.1-flash", system="s", messages=[c.user("tin nhắn")], schema=MessageVerdict,
        tool_name=TOOL, tool_description="d", max_tokens=300, case_id="case-1", purpose="checker",
        budget=budget, effort="medium")
    assert result.value.risk == "high" and result.attempts == 2
    first, second = transport.requests[0][2], transport.requests[1][2]
    assert first["reasoning_effort"] == "medium" and first["tool_choice"] == {"type": "function", "function": {"name": TOOL}}
    assert second["messages"][-1]["role"] == "tool" and second["messages"][-1]["tool_call_id"] == "call_1"
    # 2 lần x (100 vào x 0.20 + 20 ra x 0.60) / 1e6
    assert result.cost_usd == pytest.approx(2 * (100 * 0.20 + 20 * 0.60) / 1e6)


def test_api_key_is_sent_only_in_header_and_never_in_errors():
    transport = FakeTransport((401, {"error": {"message": f"bad key {KEY}", "type": "auth"}}))
    client = OpenAICompatClient(api_key=KEY, transport=transport)
    with pytest.raises(LLMAccessDenied) as err:
        client.converse(request_for())
    url, headers, body = transport.requests[0]
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in json.dumps(body) and KEY not in str(err.value)


@pytest.mark.parametrize(("status", "error"), [(401, LLMAccessDenied), (402, LLMAccessDenied), (404, LLMAccessDenied),
                                                (429, LLMThrottled), (400, LLMValidationError), (500, LLMUnavailable)])
def test_http_errors_are_translated(status, error):
    client = OpenAICompatClient(api_key=KEY, transport=FakeTransport((status, {"error": {"message": "x"}})))
    with pytest.raises(error):
        client.converse(request_for())


def test_network_errors_and_garbage_are_llm_errors():
    with pytest.raises(LLMTimeout):
        OpenAICompatClient(api_key=KEY, transport=FakeTransport(LLMTimeout("t"))).converse(request_for())
    garbage = OpenAICompatClient(api_key=KEY, transport=FakeTransport((200, ["not", "an", "object"])))
    with pytest.raises(LLMUnavailable):
        garbage.converse(request_for())
    with pytest.raises(LLMUnavailable):
        OpenAICompatClient(api_key=KEY, transport=FakeTransport((200, {"choices": []}))).converse(request_for())


def test_client_requires_key_and_https(monkeypatch):
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    with pytest.raises(LLMConfigError):
        OpenAICompatClient(transport=FakeTransport())
    with pytest.raises(LLMConfigError):
        OpenAICompatClient(api_key=KEY, base_url="http://api.example.com", transport=FakeTransport())


def test_routing_client_picks_provider_per_request():
    bedrock = FakeClient(tool_reply(TOOL, VALID))
    transport = FakeTransport(ok(tool_call(VALID)))
    router = RoutingClient(bedrock=bedrock, deepinfra=OpenAICompatClient(api_key=KEY, transport=transport))
    router.converse(request_for())
    assert bedrock.calls == 0 and len(transport.requests) == 1
    router.converse(ConverseRequest(model_id="x", messages=[c.user("hi")], max_tokens=5))
    assert bedrock.calls == 1


def test_missing_deepinfra_key_does_not_break_bedrock(monkeypatch):
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    router = RoutingClient(bedrock=FakeClient(tool_reply(TOOL, VALID)))
    router.converse(ConverseRequest(model_id="x", messages=[c.user("hi")], max_tokens=5))
    with pytest.raises(LLMConfigError):
        router.converse(request_for())


def test_kimi_does_not_receive_temperature(monkeypatch):
    monkeypatch.setenv("GIOVANG_MODEL_ID_KIMI_K3", "test.kimi")
    req = build_request(get_model("kimi-k3"), system="s", messages=[c.user("x")], max_tokens=50, temperature=0.0)
    assert "temperature" not in req.to_api()["inferenceConfig"]


class _Pool:
    def __init__(self, *outcomes):
        self.outcomes, self.calls, self.cleared = list(outcomes), 0, 0

    def request(self, *args, **kwargs):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def clear(self):
        self.cleared += 1


class _Resp:
    status, data = 200, b"{}"


def _transport(*outcomes):
    t = Urllib3Transport()
    t._pool = _Pool(*outcomes)
    return t


def test_transport_retries_once_only_when_connection_never_opened():
    import urllib3

    refused = urllib3.exceptions.NewConnectionError(None, "refused")
    t = _transport(refused, _Resp())
    assert t.post("https://x", {}, b"") == (200, b"{}")
    assert t._pool.calls == 2
    t = _transport(refused, refused)
    with pytest.raises(LLMUnavailable) as err:
        t.post("https://x", {}, b"")
    assert not err.value.maybe_billed and t._pool.calls == 2


@pytest.mark.parametrize("make", [
    lambda u: u.exceptions.SSLError("bad record mac"),
    lambda u: u.exceptions.ProtocolError("connection reset"),
])
def test_transport_never_retries_after_request_may_have_been_sent(make):
    import urllib3

    t = _transport(make(urllib3))
    with pytest.raises(LLMConnectionLost) as err:
        t.post("https://x", {}, b"")
    assert err.value.maybe_billed and t._pool.calls == 1


def test_transport_timeout_is_not_retried():
    import urllib3

    t = _transport(urllib3.exceptions.ReadTimeoutError(None, "u", "t"))
    with pytest.raises(LLMTimeout):
        t.post("https://x", {}, b"")
    assert t._pool.calls == 1


def test_transport_drops_connection_after_every_call():
    import urllib3

    t = _transport(_Resp(), urllib3.exceptions.ProtocolError("reset"))
    t.post("https://x", {}, b"")
    with pytest.raises(LLMConnectionLost):
        t.post("https://x", {}, b"")
    assert t._pool.cleared == 2


def test_connection_lost_after_send_is_charged_at_reserved_amount(tmp_path):
    transport = FakeTransport(LLMConnectionLost("ProtocolError"), LLMConnectionLost("ProtocolError"))
    client = OpenAICompatClient(api_key=KEY, transport=transport)
    budget = Budget(daily_usd=1.0, log_path=tmp_path / "u.jsonl")
    with pytest.raises(LLMConnectionLost):
        structured_call(
            client, model="deepseek-v4.1-flash", system="s", messages=[c.user("x")], schema=MessageVerdict,
            tool_name=TOOL, tool_description="d", max_tokens=1000, case_id="case-1", purpose="checker", budget=budget)
    # Gọi lại một lần; cả hai lần đều có thể đã bị tính tiền.
    assert len(transport.requests) == 2
    assert budget.spent_today() == pytest.approx(2 * 1000 * 0.60 / 1e6)
