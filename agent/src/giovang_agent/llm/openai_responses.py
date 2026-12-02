"""Bộ chuyển đổi cho OpenAI Responses API (`POST /responses`), dùng cho dòng GPT-6 (ví dụ `gpt-6.1-terra`).

Trang model ghi "Tool calling requires the Responses API", nên `/chat/completions` (`openai_compat`) không
dùng được khi cần công cụ. Bộ chuyển đổi này đổi `ConverseRequest`/`ConverseResponse` qua lại như
`openai_compat`, nên `structured_call`, ngân sách và vòng lặp agent không biết model nằm ở đâu.

Quy tắc an toàn giống `openai_compat`:
- không tự gọi lại khi hết thời gian chờ: lần gọi có thể đã bị tính tiền;
- không ghi nội dung yêu cầu hay trả lời vào log;
- khóa API chỉ nằm trong header, không bao giờ vào thông báo lỗi;
- luôn `store: false`: dữ liệu nạn nhân không được lưu phía OpenAI.

Vì không lưu phía máy chủ, suy luận giữa các lượt phải gửi lại bằng tay: trả lời có một khối
`{"openaiOutput": [...]}` giữ nguyên các mục `output` (gồm `reasoning` có `encrypted_content`), lượt sau
gửi lại đúng thứ tự đó. Tài liệu: https://developers.openai.com/api/docs/guides/reasoning
("Preserve reasoning without stored responses").
"""

import json
import logging
import os
import time
from typing import Any

from .client import (
    Block,
    ConverseRequest,
    ConverseResponse,
    LLMConfigError,
    LLMError,
    LLMUnavailable,
    Message,
    Usage,
)
from .openai_compat import (
    DEFAULT_CONNECT_TIMEOUT_S,
    Transport,
    Urllib3Transport,
    _data_url,
    _parse_arguments,
    _tool_result_text,
    translate_http_error,
)

logger = logging.getLogger(__name__)

OPENAI_BASE_URL = "https://api.openai.com/v1"
ENV_OPENAI_KEY = "OPENAI_API_KEY"
DEFAULT_READ_TIMEOUT_S = 180.0  # model suy luận đọc ảnh có thể nghĩ lâu trước khi trả lời

# Khối riêng trong `ConverseResponse.content`: các mục `output` gốc để gửi lại ở lượt sau.
# `ConverseResponse.text` và `.tool_uses` chỉ đọc khối có khóa `text`/`toolUse`, nên bỏ qua khối này.
OUTPUT_BLOCK = "openaiOutput"

# "high": đọc chữ số nhỏ trên biên lai. Tài liệu còn có "original" (chưa thử).
IMAGE_DETAIL = "high"

_REASONING_INCLUDE = "reasoning.encrypted_content"
_ERROR_STATUSES = frozenset({"failed", "cancelled", "queued", "in_progress"})


# ---------------------------------------------------------------------------
# Dịch yêu cầu
# ---------------------------------------------------------------------------


def _developer_item(system: list[Block]) -> dict[str, Any] | None:
    """System của Converse thành tin `developer` đầu `input` (không dùng `instructions`).

    Với dòng GPT-6, chỉ dẫn dùng lại đặt ở tin developer đầu `input` mới được cache. Khối `cachePoint`
    bị bỏ: OpenAI tự đặt điểm cache ở cuối nhóm tin developer đầu tiên (chế độ implicit).
    """
    system_text = "\n\n".join(b["text"] for b in system if "text" in b)
    if not system_text:
        return None
    return {"role": "developer", "content": [{"type": "input_text", "text": system_text}]}


def _user_items(content: list[Block]) -> list[dict[str, Any]]:
    """Một lượt `user`: các `function_call_output` (kết quả công cụ) rồi một tin `user`."""
    outputs = [
        {"type": "function_call_output", "call_id": b["toolResult"]["toolUseId"], "output": _tool_result_text(b)}
        for b in content
        if "toolResult" in b
    ]
    parts: list[dict[str, Any]] = []
    for b in content:
        if "text" in b:
            parts.append({"type": "input_text", "text": b["text"]})
        elif "image" in b:
            parts.append({"type": "input_image", "image_url": _data_url(b), "detail": IMAGE_DETAIL})
    return [*outputs, *([{"role": "user", "content": parts}] if parts else [])]


def _assistant_items(content: list[Block]) -> list[dict[str, Any]]:
    """Một lượt `assistant`. Có khối `openaiOutput` thì gửi lại nguyên văn, bỏ `text`/`toolUse` cùng lượt.

    Không có (lượt dựng tay hoặc từ nhà cung cấp khác) thì dựng lại. Tin assistant dùng dạng
    `EasyInputMessage` với `content` là chuỗi: dạng `output_text` trong mảng là `ResponseOutputMessage`,
    loại này bắt buộc có `id` và `status` theo API reference, ta không có.
    """
    replay = [item for b in content if OUTPUT_BLOCK in b for item in b[OUTPUT_BLOCK]]
    if replay:
        return replay
    items: list[dict[str, Any]] = []
    for b in content:
        if "text" in b and b["text"]:
            items.append({"type": "message", "role": "assistant", "content": b["text"]})
        elif "toolUse" in b:
            use = b["toolUse"]
            raw = use.get("input")
            # Đối số hỏng được giữ dạng chuỗi (xem `_parse_arguments`): gửi lại đúng chuỗi đó.
            arguments = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
            items.append({"type": "function_call", "call_id": use["toolUseId"], "name": use["name"], "arguments": arguments})
    return items


def _translate_input(system: list[Block], messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    developer = _developer_item(system)
    if developer is not None:
        out.append(developer)
    for message in messages:
        if message["role"] == "assistant":
            out.extend(_assistant_items(message["content"]))
        else:
            out.extend(_user_items(message["content"]))
    return out


def _translate_tool_choice(choice: dict[str, Any]) -> Any:
    if "tool" in choice:
        return {"type": "function", "name": choice["tool"]["name"]}
    if "any" in choice:
        return "required"
    return "auto"


def build_body(request: ConverseRequest) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": request.model_id,
        "input": _translate_input(request.system, request.messages),
        # Gồm cả token suy luận. Phần cộng thêm cho suy luận do `build_request` lo.
        "max_output_tokens": request.max_tokens,
    }
    if request.temperature is not None:
        body["temperature"] = request.temperature
    if request.tool_config:
        body["tools"] = [
            {
                "type": "function",
                "name": t["toolSpec"]["name"],
                "description": t["toolSpec"].get("description", ""),
                "parameters": t["toolSpec"]["inputSchema"]["json"],
                # Rõ ràng tắt strict: schema sinh từ pydantic có trường tùy chọn, `pattern`, `maxLength`,
                # không hợp chế độ strict. Bỏ trống thì Responses tự thử chuẩn hóa sang strict.
                "strict": False,
            }
            for t in request.tool_config.get("tools", [])
            if "toolSpec" in t
        ]
        if "toolChoice" in request.tool_config:
            body["tool_choice"] = _translate_tool_choice(request.tool_config["toolChoice"])
    for key, value in (request.additional_fields or {}).items():
        if key == "reasoning_effort":  # "none" tắt suy luận
            body["reasoning"] = {**body.get("reasoning", {}), "effort": value}
        elif key == "reasoning" and isinstance(value, dict):
            body["reasoning"] = {**value, **body.get("reasoning", {})}
        else:
            body[key] = value
    # Đặt sau `additional_fields` để không gì ghi đè được: dữ liệu nạn nhân không lưu phía OpenAI.
    body["store"] = False
    include = [str(x) for x in body.get("include") or []]
    body["include"] = include if _REASONING_INCLUDE in include else [*include, _REASONING_INCLUDE]
    return body


# ---------------------------------------------------------------------------
# Dịch trả lời
# ---------------------------------------------------------------------------


def _message_blocks(item: dict[str, Any]) -> list[Block]:
    blocks: list[Block] = []
    for part in item.get("content") or []:
        if part.get("type") == "output_text" and part.get("text"):
            blocks.append({"text": str(part["text"])})
        elif part.get("type") == "refusal" and part.get("refusal"):
            blocks.append({"text": str(part["refusal"])})
    return blocks


def _usage(raw: dict[str, Any]) -> Usage:
    """Đổi usage của Responses sang quy ước Bedrock: `input_tokens` không gồm token đọc hay ghi cache.

    Theo API reference, `input_tokens` là tổng; `input_tokens_details.cached_tokens` là token đọc cache,
    `cache_write_tokens` là token ghi cache (chia `ttl_30m_tokens` / `ttl_12h_tokens`).
    """
    usage = raw.get("usage") or {}
    details = usage.get("input_tokens_details") or {}
    total = int(usage.get("input_tokens") or 0)
    cached = int(details.get("cached_tokens") or 0)
    uncached = max(0, total - cached)
    if "cache_write_tokens" in details:
        written = min(uncached, int(details.get("cache_write_tokens") or 0))
        # Ghi 12 giờ tính 2,5 lần giá input, gấp đôi ghi 30 phút (1,25 lần, giá `cache_write_per_mtok`).
        # `Usage` chỉ có một loại ghi cache nên đếm token 12 giờ hai lần để trần chi tiêu tính đúng tiền.
        # Ta không bật "12h"; chỉ xảy ra nếu ai đó truyền `prompt_cache_options` qua `additional_fields`.
        ttl_12h = int((details.get("cache_write_tokens_details") or {}).get("ttl_12h_tokens") or 0)
        cache_write = written + min(written, ttl_12h)
        plain = uncached - written
    else:
        # Trả lời không có trường ghi cache: coi toàn bộ input chưa cache là ghi cache. An toàn cho trần
        # chi tiêu, có thể tính dư tối đa 25% phần input này (giá ghi 1,25 lần input thường).
        cache_write = uncached
        plain = 0
    return Usage(
        input_tokens=plain,
        output_tokens=int(usage.get("output_tokens") or 0),  # đã gồm token suy luận
        cache_read_input_tokens=cached,
        cache_write_input_tokens=cache_write,
    )


def _stop_reason(raw: dict[str, Any], content: list[Block]) -> str:
    status = raw.get("status")
    reason = str((raw.get("incomplete_details") or {}).get("reason") or "")
    if status == "incomplete" and reason == "max_output_tokens":
        return "max_tokens"
    if reason == "content_filter":
        return "content_filtered"
    if any("toolUse" in b for b in content):
        return "tool_use"
    if status == "incomplete":
        # Lý do khác ("max_messages", "steered"...): giữ nguyên để lớp trên không coi là trả lời đủ.
        return reason or "incomplete"
    return "end_turn"


def parse_response(raw: dict[str, Any], *, latency_ms: int) -> ConverseResponse:
    error = raw.get("error")
    status = raw.get("status")
    if error or status in _ERROR_STATUSES:
        # Chỉ giữ mã lỗi, không chép `message` (có thể trích lời nhắc).
        code = str(error.get("code") or "") if isinstance(error, dict) else ""
        raise LLMUnavailable(f"response {status or 'error'} {code}".strip(), aws_code=code or None)
    output = raw.get("output")
    if not isinstance(output, list):
        raise LLMUnavailable("trả lời không có output")
    content: list[Block] = []
    for item in output:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "message":
            content.extend(_message_blocks(item))
        elif kind == "function_call":
            content.append(
                {"toolUse": {"toolUseId": str(item.get("call_id", "")), "name": str(item.get("name", "")),
                             "input": _parse_arguments(item.get("arguments"))}}
            )
    if output:
        content.append({OUTPUT_BLOCK: list(output)})
    return ConverseResponse(
        content=content,
        stop_reason=_stop_reason(raw, content),
        usage=_usage(raw),
        latency_ms=latency_ms,
    )


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class OpenAIResponsesClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str = OPENAI_BASE_URL,
        transport: Transport | None = None,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_S,
        read_timeout: float = DEFAULT_READ_TIMEOUT_S,
    ) -> None:
        self._api_key = api_key or os.environ.get(ENV_OPENAI_KEY, "").strip()
        if not self._api_key:
            raise LLMConfigError(f"thiếu {ENV_OPENAI_KEY}")
        if not base_url.startswith("https://"):
            raise LLMConfigError("base_url phải là https")  # không gửi khóa qua kết nối không mã hóa
        self._url = base_url.rstrip("/") + "/responses"
        self._transport = transport or Urllib3Transport(connect_timeout=connect_timeout, read_timeout=read_timeout)

    def converse(self, request: ConverseRequest) -> ConverseResponse:
        body = json.dumps(build_body(request), ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"}
        started = time.perf_counter()
        try:
            status, data = self._transport.post(self._url, headers, body)
        except LLMError as exc:
            logger.warning("openai-responses lỗi mạng: %s", exc.code)
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        try:
            payload = json.loads(data)
        except ValueError:
            payload = None
        if status != 200:
            error = translate_http_error(status, payload)
            logger.warning("openai-responses lỗi: %s (HTTP %s)", error.code, status)
            raise error
        if not isinstance(payload, dict):
            raise LLMUnavailable("trả lời không phải JSON")
        try:
            return parse_response(payload, latency_ms=latency_ms)
        except LLMError as exc:
            logger.warning("openai-responses trả lời lỗi: %s (%s)", exc.code, exc.aws_code or "-")
            raise
