"""Lớp mỏng quanh Bedrock Converse.

- `LLMClient`: giao diện một hàm `converse(request)`, dùng chung cho `BedrockClient` và `FakeClient`.
- Lỗi của boto3 được đổi thành `LLMError` và các lớp con. Mọi `LLMError` đều nghĩa là
  "không có model, chuyển nhập tay".
- Không ghi nội dung prompt hay câu trả lời vào log: có dữ liệu cá nhân của nạn nhân.
- Thông tin đăng nhập chỉ lấy từ chuỗi mặc định của boto3.
"""

import logging
import os
import time
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

Block = dict[str, Any]
Message = dict[str, Any]

_MAX_ERROR_MESSAGE = 300

# ---------------------------------------------------------------------------
# Lỗi
# ---------------------------------------------------------------------------


class LLMError(Exception):
    """Gốc của mọi lỗi lớp gọi model. Bắt lớp này để chuyển sang nhập tay."""

    code: str = "llm_error"
    retryable: bool = False
    # True khi yêu cầu có thể đã tới model: lỗi xảy ra lúc chờ hoặc lúc nhận câu trả lời.
    # Khi đó trần chi tiêu ghi số tiền đã giữ chỗ thay vì 0.
    maybe_billed: bool = False

    def __init__(self, message: str = "", *, aws_code: str | None = None) -> None:
        super().__init__(message[:_MAX_ERROR_MESSAGE])
        self.aws_code = aws_code


class LLMConfigError(LLMError):
    """Thiếu cấu hình: vùng, model id, bí danh model."""

    code = "config"


class LLMThrottled(LLMError):
    """Vượt hạn mức của tài khoản hoặc model tạm quá tải."""

    code = "throttled"
    retryable = True


class LLMAccessDenied(LLMError):
    """Không có quyền, chưa bật model, sai model id, thiếu hoặc hết hạn thông tin đăng nhập."""

    code = "access_denied"


class LLMValidationError(LLMError):
    """Bedrock từ chối yêu cầu (sai dạng khối, schema không hợp lệ, quá dài)."""

    code = "validation"


class LLMTimeout(LLMError):
    code = "timeout"
    retryable = True
    maybe_billed = True


class LLMUnavailable(LLMError):
    """Lỗi phía dịch vụ hoặc mạng."""

    code = "unavailable"
    retryable = True


class LLMConnectionLost(LLMUnavailable):
    """Kết nối đứt sau khi yêu cầu đã gửi đi: model có thể đã chạy và tính tiền."""

    code = "connection_lost"
    maybe_billed = True


_AWS_ERROR_MAP: dict[str, type[LLMError]] = {
    "ThrottlingException": LLMThrottled,
    "ModelNotReadyException": LLMThrottled,
    "ServiceQuotaExceededException": LLMThrottled,
    "TooManyRequestsException": LLMThrottled,
    "AccessDeniedException": LLMAccessDenied,
    "ResourceNotFoundException": LLMAccessDenied,  # sai model id hoặc chưa điền form dùng model
    "UnrecognizedClientException": LLMAccessDenied,
    "InvalidClientTokenId": LLMAccessDenied,
    "InvalidSignatureException": LLMAccessDenied,
    "ExpiredTokenException": LLMAccessDenied,
    "ExpiredToken": LLMAccessDenied,
    "ValidationException": LLMValidationError,
    "ModelTimeoutException": LLMTimeout,
    "InternalServerException": LLMUnavailable,
    "ModelErrorException": LLMUnavailable,
    "ServiceUnavailableException": LLMUnavailable,
}


def translate_error(exc: BaseException) -> LLMError:
    """Đổi lỗi của botocore thành `LLMError`. Lỗi lạ thành `LLMUnavailable`."""
    from botocore import exceptions as bx

    if isinstance(exc, LLMError):
        return exc
    if isinstance(exc, bx.ClientError):
        err = exc.response.get("Error", {})
        aws_code = str(err.get("Code", ""))
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        cls = _AWS_ERROR_MAP.get(aws_code)
        if cls is None:
            cls = LLMThrottled if status in (429, 529) else LLMUnavailable
        return cls(f"{aws_code}: {err.get('Message', '')}", aws_code=aws_code)
    if isinstance(exc, (bx.ReadTimeoutError, bx.ConnectTimeoutError)):
        return LLMTimeout(type(exc).__name__)
    if isinstance(exc, (bx.NoCredentialsError, bx.PartialCredentialsError, bx.CredentialRetrievalError)):
        return LLMAccessDenied(type(exc).__name__)
    if isinstance(exc, bx.NoRegionError):
        return LLMConfigError("thiếu vùng AWS")
    if isinstance(exc, bx.ParamValidationError):
        return LLMValidationError(str(exc))
    if isinstance(exc, bx.ConnectionClosedError):
        return LLMConnectionLost(type(exc).__name__)
    if isinstance(exc, (bx.EndpointConnectionError, bx.ConnectionError, bx.HTTPClientError)):
        return LLMUnavailable(type(exc).__name__)
    return LLMUnavailable(type(exc).__name__)


# ---------------------------------------------------------------------------
# Yêu cầu và kết quả
# ---------------------------------------------------------------------------


class ConverseRequest(BaseModel):
    """Một lần gọi Converse. `to_api()` cho đúng tham số của `boto3 converse`."""

    model_config = ConfigDict(frozen=True)

    model_id: str
    system: list[Block] = Field(default_factory=list)
    messages: list[Message]
    max_tokens: int = Field(gt=0)
    temperature: float | None = Field(default=None, ge=0, le=1)
    tool_config: dict[str, Any] | None = None
    # Nơi model chạy: "bedrock" hoặc "deepinfra". `RoutingClient` chọn client theo trường này.
    provider: str = "bedrock"
    # Tham số riêng của từng model, ví dụ chế độ suy luận (`thinking`, `reasoning_effort`).
    additional_fields: dict[str, Any] | None = None

    def to_api(self) -> dict[str, Any]:
        inference: dict[str, Any] = {"maxTokens": self.max_tokens}
        if self.temperature is not None:
            inference["temperature"] = self.temperature
        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "messages": self.messages,
            "inferenceConfig": inference,
        }
        if self.system:
            kwargs["system"] = self.system
        if self.tool_config is not None:
            kwargs["toolConfig"] = self.tool_config
        if self.additional_fields:
            kwargs["additionalModelRequestFields"] = self.additional_fields
        return kwargs


class Usage(BaseModel):
    """Token của một lần gọi. Theo Bedrock, `input_tokens` không gồm token đọc hay ghi cache."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cache_read_input_tokens: int = Field(default=0, ge=0)
    cache_write_input_tokens: int = Field(default=0, ge=0)

    @classmethod
    def from_api(cls, raw: dict[str, Any] | None) -> "Usage":
        raw = raw or {}
        return cls(
            input_tokens=raw.get("inputTokens", 0),
            output_tokens=raw.get("outputTokens", 0),
            cache_read_input_tokens=raw.get("cacheReadInputTokens", 0),
            cache_write_input_tokens=raw.get("cacheWriteInputTokens", 0),
        )


class ToolUse(BaseModel):
    tool_use_id: str
    name: str
    input: Any


class ConverseResponse(BaseModel):
    """`content` giữ nguyên các khối model trả về để gửi lại được trong lượt sau."""

    content: list[Block] = Field(default_factory=list)
    stop_reason: str
    usage: Usage = Field(default_factory=Usage)
    latency_ms: int = Field(default=0, ge=0)  # đo ở phía client, gồm cả lần thử lại

    @property
    def text(self) -> str:
        return "".join(b["text"] for b in self.content if "text" in b)

    @property
    def tool_uses(self) -> list[ToolUse]:
        return [
            ToolUse(tool_use_id=b["toolUse"]["toolUseId"], name=b["toolUse"]["name"], input=b["toolUse"].get("input"))
            for b in self.content
            if "toolUse" in b
        ]

    def as_message(self) -> Message:
        """Lượt của model, để nối vào `messages` của lần gọi sau."""
        return {"role": "assistant", "content": list(self.content)}

    @classmethod
    def from_api(cls, raw: dict[str, Any], *, latency_ms: int) -> "ConverseResponse":
        message = (raw.get("output") or {}).get("message") or {}
        return cls(
            content=list(message.get("content") or []),
            stop_reason=str(raw.get("stopReason", "")),
            usage=Usage.from_api(raw.get("usage")),
            latency_ms=latency_ms,
        )


@runtime_checkable
class LLMClient(Protocol):
    def converse(self, request: ConverseRequest) -> ConverseResponse: ...


# ---------------------------------------------------------------------------
# Bedrock
# ---------------------------------------------------------------------------

DEFAULT_CONNECT_TIMEOUT_S = 5.0
DEFAULT_READ_TIMEOUT_S = 90.0
# Không để botocore tự gọi lại: một lần hết thời gian chờ có thể đã bị tính tiền, gọi lại là trả hai lần
# mà người dùng phải chờ gấp đôi. Lỗi thì chuyển sang nhập tay ngay.
DEFAULT_MAX_ATTEMPTS = 1


class BedrockClient:
    """Gọi `bedrock-runtime` `converse`. Truyền `client` sẵn có để test với Stubber."""

    def __init__(
        self,
        *,
        region: str | None = None,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_S,
        read_timeout: float = DEFAULT_READ_TIMEOUT_S,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        client: Any | None = None,
    ) -> None:
        if client is not None:
            self._client = client
            return
        import boto3
        from botocore.config import Config

        region = region or os.environ.get("AWS_REGION")
        if not region:
            raise LLMConfigError("thiếu vùng AWS: truyền `region` hoặc đặt AWS_REGION")
        config = Config(
            connect_timeout=connect_timeout,
            read_timeout=read_timeout,
            # `total_max_attempts` gồm cả lần đầu; `max_attempts` của botocore chỉ đếm lần thử lại.
            retries={"mode": "standard", "total_max_attempts": max_attempts},
        )
        try:
            self._client = boto3.client("bedrock-runtime", region_name=region, config=config)
        except Exception as exc:  # boto3 tạo client lỗi: coi như không có model
            raise translate_error(exc) from exc

    def converse(self, request: ConverseRequest) -> ConverseResponse:
        started = time.perf_counter()
        try:
            raw = self._client.converse(**request.to_api())
        except Exception as exc:
            error = translate_error(exc)
            logger.warning("bedrock converse lỗi: %s (%s)", error.code, error.aws_code or type(exc).__name__)
            raise error from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        return ConverseResponse.from_api(raw, latency_ms=latency_ms)
