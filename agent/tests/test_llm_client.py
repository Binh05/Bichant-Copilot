"""BedrockClient với botocore Stubber: dạng yêu cầu thật, đọc kết quả, đổi lỗi. Không gọi mạng."""

import boto3
import pytest
from botocore import exceptions as bx
from botocore.config import Config
from botocore.stub import Stubber

from giovang_agent.llm import (
    BedrockClient,
    Budget,
    ConverseRequest,
    LLMAccessDenied,
    LLMClient,
    LLMConfigError,
    LLMError,
    LLMThrottled,
    LLMTimeout,
    LLMUnavailable,
    LLMValidationError,
    structured_call,
)
from giovang_agent.llm import content as c
from giovang_agent.schemas import NarrativeFacts, ScamType

PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x02" * 32


@pytest.fixture(autouse=True)
def offline_aws(monkeypatch):
    """Thông tin đăng nhập giả và tắt IMDS: tạo client không chạm mạng."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("GIOVANG_MODEL_ID_CLAUDE_HAIKU_4_5", "test.haiku")


def make_boto(max_attempts: int = 1):
    config = Config(retries={"mode": "standard", "total_max_attempts": max_attempts})
    return boto3.client("bedrock-runtime", region_name="us-east-1", config=config)


def request() -> ConverseRequest:
    return ConverseRequest(
        model_id="test.haiku",
        system=[{"text": "sys"}, {"cachePoint": {"type": "default"}}],
        messages=[c.user("đọc", c.image(PNG), c.image(JPEG), c.cache_point())],
        max_tokens=256,
        temperature=0.2,
        tool_config={
            "tools": [{"toolSpec": {"name": "t", "description": "d", "inputSchema": {"json": {"type": "object"}}}}],
            "toolChoice": {"tool": {"name": "t"}},
        },
    )


RESPONSE = {
    "output": {
        "message": {
            "role": "assistant",
            "content": [
                {"text": "ok"},
                {"toolUse": {"toolUseId": "tu-1", "name": "t", "input": {"a": 1}}},
            ],
        }
    },
    "stopReason": "tool_use",
    "usage": {
        "inputTokens": 120,
        "outputTokens": 30,
        "totalTokens": 1150,
        "cacheReadInputTokens": 900,
        "cacheWriteInputTokens": 100,
    },
    "metrics": {"latencyMs": 321},
}


def test_success_parses_response():
    boto = make_boto()
    req = request()
    with Stubber(boto) as stub:
        stub.add_response("converse", RESPONSE, expected_params=req.to_api())
        resp = BedrockClient(client=boto).converse(req)
        stub.assert_no_pending_responses()
    assert resp.stop_reason == "tool_use"
    assert resp.text == "ok"
    assert [(u.tool_use_id, u.name, u.input) for u in resp.tool_uses] == [("tu-1", "t", {"a": 1})]
    assert resp.usage.model_dump() == {
        "input_tokens": 120,
        "output_tokens": 30,
        "cache_read_input_tokens": 900,
        "cache_write_input_tokens": 100,
    }
    assert resp.latency_ms >= 0
    assert resp.as_message()["content"] == RESPONSE["output"]["message"]["content"]


def test_usage_without_cache_fields():
    boto = make_boto()
    raw = {**RESPONSE, "usage": {"inputTokens": 5, "outputTokens": 6, "totalTokens": 11}}
    with Stubber(boto) as stub:
        stub.add_response("converse", raw)
        resp = BedrockClient(client=boto).converse(request())
    assert (resp.usage.cache_read_input_tokens, resp.usage.cache_write_input_tokens) == (0, 0)


@pytest.mark.parametrize(
    "code, status, expected",
    [
        ("ThrottlingException", 429, LLMThrottled),
        ("ModelNotReadyException", 429, LLMThrottled),
        ("AccessDeniedException", 403, LLMAccessDenied),
        ("ResourceNotFoundException", 404, LLMAccessDenied),
        ("ValidationException", 400, LLMValidationError),
        ("ModelTimeoutException", 408, LLMTimeout),
        ("InternalServerException", 500, LLMUnavailable),
        ("ServiceUnavailableException", 503, LLMUnavailable),
        ("ModelErrorException", 424, LLMUnavailable),
        ("SomethingNew", 529, LLMThrottled),
    ],
)
def test_client_errors_are_translated(code, status, expected):
    boto = make_boto()
    with Stubber(boto) as stub:
        stub.add_client_error("converse", service_error_code=code, service_message="msg", http_status_code=status)
        with pytest.raises(expected) as info:
            BedrockClient(client=boto).converse(request())
    assert isinstance(info.value, LLMError)
    assert info.value.aws_code == code


@pytest.mark.parametrize(
    "exc, expected",
    [
        (bx.ReadTimeoutError(endpoint_url="https://x"), LLMTimeout),
        (bx.ConnectTimeoutError(endpoint_url="https://x"), LLMTimeout),
        (bx.EndpointConnectionError(endpoint_url="https://x"), LLMUnavailable),
        (bx.NoCredentialsError(), LLMAccessDenied),
        (RuntimeError("boom"), LLMUnavailable),
    ],
)
def test_transport_errors_are_translated(monkeypatch, exc, expected):
    boto = make_boto()

    def raise_(**_kwargs):
        raise exc

    monkeypatch.setattr(boto, "converse", raise_)
    with pytest.raises(expected):
        BedrockClient(client=boto).converse(request())


def test_bad_request_shape_is_a_validation_error():
    boto = make_boto()
    bad = ConverseRequest(model_id="m", messages=[{"role": "user", "content": [{"nope": 1}]}], max_tokens=10)
    with Stubber(boto) as stub:
        stub.add_response("converse", RESPONSE)
        with pytest.raises(LLMValidationError):
            BedrockClient(client=boto).converse(bad)


def test_builds_configured_boto_client(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "ap-southeast-1")
    client = BedrockClient()
    assert isinstance(client, LLMClient)
    meta = client._client.meta
    assert meta.region_name == "ap-southeast-1"
    assert meta.service_model.service_name == "bedrock-runtime"
    assert (meta.config.connect_timeout, meta.config.read_timeout) == (5.0, 90.0)
    assert meta.config.retries["mode"] == "standard"
    # Không tự gọi lại: timeout có thể đã bị tính tiền (review giai đoạn 2, mục 1).
    assert meta.config.retries.get("total_max_attempts", meta.config.retries.get("max_attempts")) == 1
    assert BedrockClient(region="us-west-2", read_timeout=120)._client.meta.config.read_timeout == 120


def test_missing_region(monkeypatch):
    monkeypatch.delenv("AWS_REGION", raising=False)
    with pytest.raises(LLMConfigError):
        BedrockClient()


def test_structured_call_through_bedrock_stub(tmp_path):
    """Toàn bộ yêu cầu (công cụ bắt buộc, hai ảnh, cachePoint) qua kiểm tham số của botocore."""
    boto = make_boto()
    answer = {"scam_type": "task", "channel": "zalo", "confidence": "medium"}
    raw = {**RESPONSE, "output": {"message": {"role": "assistant", "content": [
        {"toolUse": {"toolUseId": "tu-9", "name": "submit_facts", "input": answer}}
    ]}}}
    budget = Budget(daily_usd=1, log_path=tmp_path / "u.jsonl")
    with Stubber(boto) as stub:
        stub.add_response("converse", raw)
        result = structured_call(
            BedrockClient(client=boto),
            model="claude-haiku-4.5",
            system=c.system("Phân tích lời kể.", c.cache_point()),
            messages=[c.user("Ảnh:", c.image(PNG), c.image(JPEG), c.cache_point())],
            schema=NarrativeFacts,
            tool_name="submit_facts",
            tool_description="Trả dữ kiện lời kể.",
            max_tokens=500,
            case_id="case-7",
            purpose="narrative",
            budget=budget,
        )
    assert result.value.scam_type is ScamType.TASK
    # Haiku 4.5: 120*1.00 + 30*5.00 + 900*0.10 + 100*1.25 (USD / 1e6 token)
    assert result.cost_usd == pytest.approx((120 + 150 + 90 + 125) / 1e6)
