"""Gọi model có đếm tiền, và lấy đầu ra theo schema Pydantic bằng một công cụ bắt buộc.

`structured_call` bắt model trả lời bằng cách gọi đúng một công cụ có `inputSchema` là schema
JSON của model Pydantic. Kết quả sai schema được gửi lại thành `toolResult` lỗi để model tự sửa.

Schema được gỡ hết `$ref`/`$defs` trước khi gửi: tài liệu AWS chỉ ghi `$ref` nội bộ được hỗ trợ
ở chế độ structured outputs (`strict`), không ghi gì cho công cụ thường.
"""

import copy
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar, overload

from pydantic import BaseModel, ValidationError

from .budget import Budget, UsageRecord, default_budget
from .client import Block, ConverseRequest, ConverseResponse, LLMClient, LLMError, LLMTimeout, Message, Usage
from .content import strip_cache_points, strip_cache_points_from_messages, text, tool_result
from .pricing import ModelSpec, REASONING_HEADROOM, compute_cost, get_model

M = TypeVar("M", bound=BaseModel)
T = TypeVar("T")

_TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_MAX_REPORTED_ERRORS = 20

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Thay mọi `{"$ref": "#/$defs/X"}` bằng nội dung của X và bỏ `$defs`. Schema đệ quy thì lỗi.

    Khóa đi kèm `$ref` (ví dụ `description`, `default`) được giữ và đè lên nội dung của X.
    """
    defs: dict[str, Any] = {**schema.get("definitions", {}), **schema.get("$defs", {})}

    def resolve(node: Any, stack: tuple[str, ...]) -> Any:
        if isinstance(node, list):
            return [resolve(item, stack) for item in node]
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref")
        if isinstance(ref, str):
            match = re.fullmatch(r"#/(?:\$defs|definitions)/(.+)", ref)
            if match is None or match.group(1) not in defs:
                raise ValueError(f"$ref không gỡ được: {ref}")
            name = match.group(1)
            if name in stack:
                raise ValueError(f"schema đệ quy qua {name}")
            target = resolve(defs[name], (*stack, name))
            siblings = {k: resolve(v, stack) for k, v in node.items() if k != "$ref"}
            return {**target, **siblings}
        return {k: resolve(v, stack) for k, v in node.items() if k not in ("$defs", "definitions")}

    return resolve(copy.deepcopy(schema), ())


_LITERAL_KEYS = frozenset({"default", "enum", "const", "examples"})


def drop_titles(node: Any) -> Any:
    """Bỏ `title` Pydantic tự sinh (như "ReaderField[Annotated[...]]"): tốn token, không giúp model.

    Thuộc tính tên "title" (ví dụ `PlanDraftItem.title`) vẫn giữ: giá trị của nó là schema, không phải chuỗi.
    """
    if isinstance(node, list):
        return [drop_titles(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {
        k: (v if k in _LITERAL_KEYS else drop_titles(v))
        for k, v in node.items()
        if not (k == "title" and isinstance(v, str))
    }


def tool_input_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Schema JSON cho `inputSchema.json`: không còn `$ref` và `title` tự sinh, gốc là object."""
    schema = drop_titles(inline_refs(model.model_json_schema()))
    if schema.get("type") != "object":
        raise ValueError("schema công cụ phải là object ở gốc")
    return schema


def forced_tool_config(spec: ModelSpec, *, name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    if not _TOOL_NAME.fullmatch(name):
        raise ValueError("tên công cụ phải khớp [a-zA-Z0-9_-]{1,64}")
    if not description:
        raise ValueError("mô tả công cụ không được rỗng")
    choice: dict[str, Any] = {"tool": {"name": name}} if spec.tool_choice == "tool" else {"any": {}}
    return {
        "tools": [{"toolSpec": {"name": name, "description": description, "inputSchema": {"json": schema}}}],
        "toolChoice": choice,
    }


# ---------------------------------------------------------------------------
# Một lần gọi có đếm tiền
# ---------------------------------------------------------------------------


def resolve_model(model: str | ModelSpec) -> ModelSpec:
    return model if isinstance(model, ModelSpec) else get_model(model)


def build_request(
    spec: ModelSpec,
    *,
    system: str | Sequence[Block],
    messages: Sequence[Message],
    max_tokens: int,
    temperature: float | None = None,
    tool_config: dict[str, Any] | None = None,
    model_id: str | None = None,
    effort: str | None = None,
) -> ConverseRequest:
    """Tạo yêu cầu cho model: bỏ khối model không nhận, gắn tham số suy luận theo `effort`.

    `effort=None` dùng mức mặc định của model (`ModelSpec.default_effort`). Khi bật suy luận, giới hạn
    output được cộng `REASONING_HEADROOM` vì token suy luận tính vào giới hạn này.
    """
    effort = effort or spec.default_effort
    system_blocks = [text(system)] if isinstance(system, str) else list(system)
    message_list = list(messages)
    if not spec.cache_points:
        system_blocks = strip_cache_points(system_blocks)
        message_list = strip_cache_points_from_messages(message_list)
        if tool_config is not None:
            tool_config = {**tool_config, "tools": strip_cache_points(tool_config.get("tools", []))}
    if spec.strip_reasoning_history:
        message_list = strip_reasoning_blocks(message_list)
    reasoning = spec.reasoning_fields(effort)
    thinking_on = effort != "off" and bool(reasoning)
    if not spec.accepts_temperature:
        temperature = None
    if thinking_on and spec.forced_tool_blocks_reasoning and tool_config and "tool" in tool_config.get("toolChoice", {}):
        tool_config = {**tool_config, "toolChoice": {"auto": {}}}  # Claude: suy luận chỉ đi với `auto`
    if thinking_on:
        temperature = None  # model suy luận không nhận nhiệt độ tùy chọn
    return ConverseRequest(
        model_id=model_id or spec.model_id(),
        system=system_blocks,
        messages=message_list,
        max_tokens=max(max_tokens + (REASONING_HEADROOM[effort] if thinking_on else 0), spec.min_max_tokens),
        temperature=temperature,
        tool_config=tool_config,
        additional_fields=reasoning or None,
        provider=spec.provider,
    )


def strip_reasoning_blocks(messages: Sequence[Message]) -> list[Message]:
    """Bỏ khối suy luận của các lượt trước (Kimi trên Converse lỗi nếu gửi lại chúng)."""
    return [
        {**m, "content": [b for b in m.get("content", []) if "reasoningContent" not in b]}
        if m.get("role") == "assistant"
        else m
        for m in messages
    ]


def metered_converse(
    client: LLMClient,
    request: ConverseRequest,
    *,
    spec: ModelSpec,
    case_id: str | None,
    purpose: str,
    budget: Budget | None = None,
) -> tuple[ConverseResponse, UsageRecord]:
    """Kiểm ngân sách, gọi, ghi tiền. Dùng cho mọi lần gọi model, kể cả vòng lặp agent.

    `BudgetExceeded` được ném trước khi gọi. Lỗi khi gọi được ghi vào log rồi ném lại.

    Lỗi mạng hoặc quá tải tạm thời được gọi lại một lần sau `RETRY_DELAY_S`. Mỗi lần gọi giữ chỗ
    và ghi tiền riêng, nên trần chi tiêu vẫn đúng. Timeout không gọi lại: người dùng đã chờ đủ lâu.
    """
    budget = budget or default_budget()
    for attempt in range(NETWORK_RETRIES + 1):
        try:
            return _metered_once(client, request, spec=spec, case_id=case_id, purpose=purpose, budget=budget)
        except LLMTimeout:
            raise
        except LLMError as exc:
            if not exc.retryable or attempt == NETWORK_RETRIES:
                raise
            _sleep(RETRY_DELAY_S)
    raise AssertionError("không tới được")  # pragma: no cover


NETWORK_RETRIES = 1
RETRY_DELAY_S = 2.0
_sleep = time.sleep


def _metered_once(
    client: LLMClient,
    request: ConverseRequest,
    *,
    spec: ModelSpec,
    case_id: str | None,
    purpose: str,
    budget: Budget,
) -> tuple[ConverseResponse, UsageRecord]:
    estimate = compute_cost(spec.price, Usage(output_tokens=request.max_tokens))
    reservation = budget.reserve(case_id=case_id, purpose=purpose, model=spec.alias, estimate_usd=estimate)
    try:
        response = client.converse(request)
    except LLMError as exc:
        # Timeout hoặc đứt kết nối sau khi gửi: model có thể đã chạy xong và tính tiền, ghi số tiền đã giữ chỗ.
        cost = reservation.estimate_usd if exc.maybe_billed else 0.0
        budget.record(reservation, usage=None, cost_usd=cost, latency_ms=0, outcome=exc.code)
        raise
    except Exception:
        budget.record(reservation, usage=None, cost_usd=0.0, latency_ms=0, outcome="unexpected")
        raise
    record = budget.record(
        reservation,
        usage=response.usage,
        cost_usd=compute_cost(spec.price, response.usage),
        latency_ms=response.latency_ms,
        outcome="ok",
    )
    return response, record


# ---------------------------------------------------------------------------
# Đầu ra theo schema
# ---------------------------------------------------------------------------


@dataclass
class StructuredResult(Generic[T]):
    value: T
    calls: list[UsageRecord]  # mọi lần gọi, kể cả lần bị sửa
    errors: list[list[str]] = field(default_factory=list)  # lỗi schema của từng lần sai

    @property
    def attempts(self) -> int:
        return len(self.calls)

    @property
    def cost_usd(self) -> float:
        return round(sum(c.cost_usd for c in self.calls), 8)


class StructuredOutputError(LLMError):
    """Model không trả được đầu ra hợp lệ sau mọi lần sửa."""

    code = "bad_output"

    def __init__(self, message: str, *, calls: list[UsageRecord], errors: list[list[str]]) -> None:
        super().__init__(message)
        self.calls = calls
        self.errors = errors


def format_errors(exc: Exception) -> list[str]:
    """Lỗi kiểm schema, không kèm giá trị model đã trả."""
    if isinstance(exc, ValidationError):
        lines = [
            f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
            for e in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
    else:
        lines = [str(exc)[:500] or type(exc).__name__]
    if len(lines) > _MAX_REPORTED_ERRORS:
        lines = [*lines[:_MAX_REPORTED_ERRORS], f"... và {len(lines) - _MAX_REPORTED_ERRORS} lỗi khác"]
    return lines


def _error_result(spec: ModelSpec, tool_use_id: str, message: str) -> Block:
    if spec.tool_result_status:
        return tool_result(tool_use_id, message, status="error")
    return tool_result(tool_use_id, f"ERROR: {message}")


@overload
def structured_call(
    client: LLMClient,
    *,
    model: str | ModelSpec,
    system: str | Sequence[Block],
    messages: Sequence[Message],
    schema: type[M],
    tool_name: str,
    tool_description: str,
    max_tokens: int,
    case_id: str | None,
    purpose: str,
    budget: Budget | None = None,
    repair_attempts: int = 1,
    parse: None = None,
    temperature: float | None = None,
    effort: str | None = None,
) -> StructuredResult[M]: ...


@overload
def structured_call(
    client: LLMClient,
    *,
    model: str | ModelSpec,
    system: str | Sequence[Block],
    messages: Sequence[Message],
    schema: type[BaseModel],
    tool_name: str,
    tool_description: str,
    max_tokens: int,
    case_id: str | None,
    purpose: str,
    budget: Budget | None = None,
    repair_attempts: int = 1,
    parse: Callable[[Any], T],
    temperature: float | None = None,
    effort: str | None = None,
) -> StructuredResult[T]: ...


def structured_call(
    client: LLMClient,
    *,
    model: str | ModelSpec,
    system: str | Sequence[Block],
    messages: Sequence[Message],
    schema: type[BaseModel],
    tool_name: str,
    tool_description: str,
    max_tokens: int,
    case_id: str | None,
    purpose: str,
    budget: Budget | None = None,
    repair_attempts: int = 1,
    parse: Callable[[Any], Any] | None = None,
    temperature: float | None = None,
    effort: str | None = None,
) -> StructuredResult[Any]:
    """Bắt model gọi công cụ `tool_name` với đầu vào theo `schema`, kiểm và trả kết quả.

    `parse` (nhận dict thô) thay cho `schema.model_validate`; ném `ValueError` để yêu cầu sửa.
    Mọi `LLMError` (kể cả `BudgetExceeded`, `StructuredOutputError`) nghĩa là chuyển nhập tay.
    """
    if repair_attempts < 0:
        raise ValueError("repair_attempts không được âm")
    spec = resolve_model(model)
    model_id = spec.model_id()
    tool_config = forced_tool_config(
        spec, name=tool_name, description=tool_description, schema=tool_input_schema(schema)
    )
    parser: Callable[[Any], Any] = parse or schema.model_validate
    conversation = list(messages)
    calls: list[UsageRecord] = []
    errors: list[list[str]] = []
    truncated_retry_used = False

    for attempt in range(repair_attempts + 1):
        request = build_request(
            spec,
            system=system,
            messages=conversation,
            max_tokens=max_tokens,
            temperature=temperature,
            tool_config=tool_config,
            model_id=model_id,
            effort=effort,
        )
        response, record = metered_converse(
            client, request, spec=spec, case_id=case_id, purpose=purpose, budget=budget
        )
        calls.append(record)

        if response.stop_reason == "max_tokens":
            # Đầu ra bị cắt. Thường do model sinh lặp (gặp khi đo DeepSeek, đầu ra thật chỉ vài trăm token):
            # gửi lại đúng yêu cầu đó một lần. Bị cắt lần hai thì đầu ra thật sự quá dài, dừng.
            errors.append(["stop_reason: max_tokens"])
            if truncated_retry_used:
                raise StructuredOutputError("đầu ra bị cắt vì max_tokens", calls=calls, errors=errors)
            truncated_retry_used = True
            response, record = metered_converse(
                client, request, spec=spec, case_id=case_id, purpose=purpose, budget=budget
            )
            calls.append(record)
            if response.stop_reason == "max_tokens":
                errors.append(["stop_reason: max_tokens"])
                raise StructuredOutputError("đầu ra bị cắt vì max_tokens", calls=calls, errors=errors)

        uses = response.tool_uses
        target = next((u for u in uses if u.name == tool_name), None)
        feedback: list[Block] = [
            _error_result(spec, u.tool_use_id, f"Only the tool {tool_name} may be called.")
            for u in uses
            if u is not target
        ]
        if target is None:
            problems = [f"no call to tool {tool_name} (stop_reason: {response.stop_reason})"]
            feedback.append(text(f"Answer only by calling the tool {tool_name}."))
        else:
            try:
                value = parser(target.input)
            except (ValueError, TypeError) as exc:
                problems = format_errors(exc)
                message = f"Invalid input for {tool_name}. Fix these errors and call {tool_name} again:\n- "
                feedback.insert(0, _error_result(spec, target.tool_use_id, message + "\n- ".join(problems)))
            else:
                return StructuredResult(value=value, calls=calls, errors=errors)

        errors.append(problems)
        if attempt == repair_attempts or not response.content:
            break
        conversation = [*conversation, response.as_message(), {"role": "user", "content": feedback}]

    raise StructuredOutputError(
        f"không có đầu ra hợp lệ sau {len(calls)} lần gọi", calls=calls, errors=errors
    )
