"""Bộ chuyển đổi cho các API kiểu OpenAI (`/chat/completions`), ví dụ DeepInfra.

Phần còn lại của hệ thống nói chuyện bằng `ConverseRequest` và `ConverseResponse`. Bộ chuyển đổi này
đổi qua lại, nên `structured_call`, ngân sách và bộ đọc không biết model nằm ở đâu.

Quy tắc an toàn giống phía Bedrock:
- không tự gọi lại khi hết thời gian chờ: lần gọi có thể đã bị tính tiền;
- không ghi nội dung yêu cầu hay trả lời vào log;
- khóa API chỉ nằm trong header, không bao giờ vào thông báo lỗi.
"""

import base64
import json
import logging
import os
from typing import Any, Protocol

from .client import (
    Block,
    ConverseRequest,
    ConverseResponse,
    LLMAccessDenied,
    LLMConfigError,
    LLMError,
    LLMThrottled,
    LLMConnectionLost,
    LLMTimeout,
    LLMUnavailable,
    LLMValidationError,
    Message,
    Usage,
)

logger = logging.getLogger(__name__)

DEEPINFRA_BASE_URL = "https://api.deepinfra.com/v1/openai"
ENV_DEEPINFRA_KEY = "DEEPINFRA_API_KEY"
DEFAULT_CONNECT_TIMEOUT_S = 5.0
DEFAULT_READ_TIMEOUT_S = 120.0  # model suy luận có thể nghĩ lâu trước khi trả lời

_FINISH_TO_STOP = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens", "content_filter": "content_filtered"}
_IMAGE_MIME = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg"}


class Transport(Protocol):
    """Gửi một yêu cầu POST và trả về (mã HTTP, nội dung). Ném `LLMError` khi mạng lỗi."""

    def post(self, url: str, headers: dict[str, str], body: bytes) -> tuple[int, bytes]: ...


class Urllib3Transport:
    def __init__(self, *, connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_S, read_timeout: float = DEFAULT_READ_TIMEOUT_S) -> None:
        import urllib3

        self._urllib3 = urllib3
        self._pool = urllib3.PoolManager(timeout=urllib3.Timeout(connect=connect_timeout, read=read_timeout), retries=False)

    def post(self, url: str, headers: dict[str, str], body: bytes) -> tuple[int, bytes]:
        ex = self._urllib3.exceptions
        # Chỉ gọi lại khi chưa mở được kết nối (yêu cầu chắc chắn chưa đi). SSLError có thể xảy ra
        # cả lúc nhận câu trả lời nên không gọi lại. Mỗi lần gọi dùng kết nối mới: kết nối giữ lại
        # giữa hai lần gọi (cách nhau hàng chục giây) hay bị DeepInfra đóng, làm lần sau lỗi.
        for attempt in range(2):
            try:
                response = self._pool.request("POST", url, body=body, headers=headers)
            except ex.NewConnectionError as exc:
                if attempt == 0:
                    continue
                raise LLMUnavailable(type(exc).__name__) from exc
            except ex.TimeoutError as exc:
                raise LLMTimeout(type(exc).__name__) from exc
            except ex.HTTPError as exc:
                raise LLMConnectionLost(type(exc).__name__) from exc
            finally:
                self._pool.clear()
            return response.status, response.data
        raise AssertionError("không tới được")  # pragma: no cover


# ---------------------------------------------------------------------------
# Dịch yêu cầu
# ---------------------------------------------------------------------------


def _data_url(block: Block) -> str:
    image = block["image"]
    mime = _IMAGE_MIME.get(str(image.get("format", "")).lower())
    if mime is None:
        raise LLMValidationError("định dạng ảnh không hỗ trợ")
    return f"data:{mime};base64,{base64.b64encode(image['source']['bytes']).decode('ascii')}"


def _tool_result_text(block: Block) -> str:
    parts = []
    for item in block["toolResult"].get("content", []):
        if "text" in item:
            parts.append(item["text"])
        elif "json" in item:
            parts.append(json.dumps(item["json"], ensure_ascii=False))
    return "\n".join(parts)


def _user_messages(content: list[Block]) -> list[dict[str, Any]]:
    """Một lượt `user` của Converse thành các tin `tool` (kết quả công cụ) rồi một tin `user`."""
    tool_messages = [
        {"role": "tool", "tool_call_id": b["toolResult"]["toolUseId"], "content": _tool_result_text(b)}
        for b in content
        if "toolResult" in b
    ]
    parts: list[dict[str, Any]] = []
    for b in content:
        if "text" in b:
            parts.append({"type": "text", "text": b["text"]})
        elif "image" in b:
            parts.append({"type": "image_url", "image_url": {"url": _data_url(b)}})
    return [*tool_messages, *([{"role": "user", "content": parts}] if parts else [])]


def _assistant_message(content: list[Block]) -> dict[str, Any]:
    text = "".join(b["text"] for b in content if "text" in b)
    calls = [
        {
            "id": b["toolUse"]["toolUseId"],
            "type": "function",
            "function": {"name": b["toolUse"]["name"], "arguments": json.dumps(b["toolUse"].get("input"), ensure_ascii=False)},
        }
        for b in content
        if "toolUse" in b
    ]
    message: dict[str, Any] = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = calls
    return message


def _translate_messages(system: list[Block], messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    system_text = "\n\n".join(b["text"] for b in system if "text" in b)
    if system_text:
        out.append({"role": "system", "content": system_text})
    for message in messages:
        if message["role"] == "assistant":
            out.append(_assistant_message(message["content"]))
        else:
            out.extend(_user_messages(message["content"]))
    return out


def _translate_tool_choice(choice: dict[str, Any]) -> Any:
    if "tool" in choice:
        return {"type": "function", "function": {"name": choice["tool"]["name"]}}
    if "any" in choice:
        return "required"
    return "auto"


def build_body(request: ConverseRequest) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": request.model_id,
        "messages": _translate_messages(request.system, request.messages),
        "max_tokens": request.max_tokens,
    }
    if request.temperature is not None:
        body["temperature"] = request.temperature
    if request.tool_config:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t["toolSpec"]["name"],
                    "description": t["toolSpec"].get("description", ""),
                    "parameters": t["toolSpec"]["inputSchema"]["json"],
                },
            }
            for t in request.tool_config.get("tools", [])
            if "toolSpec" in t
        ]
        if "toolChoice" in request.tool_config:
            body["tool_choice"] = _translate_tool_choice(request.tool_config["toolChoice"])
    if request.additional_fields:
        body.update(request.additional_fields)
    return body


# ---------------------------------------------------------------------------
# Dịch trả lời
# ---------------------------------------------------------------------------


def _parse_arguments(raw: Any) -> Any:
    """Đối số công cụ là chuỗi JSON. Hỏng thì giữ nguyên chuỗi để lớp trên yêu cầu model sửa."""
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def parse_response(raw: dict[str, Any], *, latency_ms: int) -> ConverseResponse:
    choices = raw.get("choices") or []
    if not choices:
        raise LLMUnavailable("trả lời không có lựa chọn nào")
    choice = choices[0]
    message = choice.get("message") or {}
    content: list[Block] = []
    if message.get("content"):
        content.append({"text": str(message["content"])})
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        content.append(
            {"toolUse": {"toolUseId": str(call.get("id", "")), "name": str(function.get("name", "")),
                         "input": _parse_arguments(function.get("arguments"))}}
        )
    usage = raw.get("usage") or {}
    cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    prompt = int(usage.get("prompt_tokens") or 0)
    stop = _FINISH_TO_STOP.get(str(choice.get("finish_reason")), str(choice.get("finish_reason") or ""))
    if stop == "end_turn" and any("toolUse" in b for b in content):
        stop = "tool_use"
    return ConverseResponse(
        content=content,
        stop_reason=stop,
        usage=Usage(
            input_tokens=max(0, prompt - cached),  # theo quy ước Bedrock, input không gồm token đọc từ cache
            output_tokens=int(usage.get("completion_tokens") or 0),
            cache_read_input_tokens=cached,
        ),
        latency_ms=latency_ms,
    )


def translate_http_error(status: int, payload: Any) -> LLMError:
    """Chỉ giữ mã lỗi và loại lỗi, không chép nội dung lời nhắc."""
    error = payload.get("error") if isinstance(payload, dict) else None
    kind = str(error.get("type") or error.get("code") or "") if isinstance(error, dict) else ""
    message = str(error.get("message") or "")[:160] if isinstance(error, dict) else ""
    label = f"HTTP {status} {kind}".strip()
    if status in (401, 403):
        return LLMAccessDenied(f"{label}: khóa API sai hoặc không có quyền", aws_code=str(status))
    if status == 402:
        return LLMAccessDenied(f"{label}: tài khoản hết số dư", aws_code=str(status))
    if status == 404:
        return LLMAccessDenied(f"{label}: sai tên model", aws_code=str(status))
    if status == 429:
        return LLMThrottled(label, aws_code=str(status))
    if status in (400, 413, 422):
        return LLMValidationError(f"{label}: {message}", aws_code=str(status))
    return LLMUnavailable(label, aws_code=str(status))


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class OpenAICompatClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = DEEPINFRA_BASE_URL,
        transport: Transport | None = None,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_S,
        read_timeout: float = DEFAULT_READ_TIMEOUT_S,
    ) -> None:
        self._api_key = api_key or os.environ.get(ENV_DEEPINFRA_KEY, "").strip()
        if not self._api_key:
            raise LLMConfigError(f"thiếu {ENV_DEEPINFRA_KEY}")
        if not base_url.startswith("https://"):
            raise LLMConfigError("base_url phải là https")  # không gửi khóa qua kết nối không mã hóa
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._transport = transport or Urllib3Transport(connect_timeout=connect_timeout, read_timeout=read_timeout)

    def converse(self, request: ConverseRequest) -> ConverseResponse:
        import time

        body = json.dumps(build_body(request), ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"}
        started = time.perf_counter()
        try:
            status, data = self._transport.post(self._url, headers, body)
        except LLMError as exc:
            logger.warning("openai-compat lỗi mạng: %s", exc.code)
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        try:
            payload = json.loads(data)
        except ValueError:
            payload = None
        if status != 200:
            error = translate_http_error(status, payload)
            logger.warning("openai-compat lỗi: %s (HTTP %s)", error.code, status)
            raise error
        if not isinstance(payload, dict):
            raise LLMUnavailable("trả lời không phải JSON")
        return parse_response(payload, latency_ms=latency_ms)
