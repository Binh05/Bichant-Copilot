"""Lớp gọi LLM: Bedrock Converse, ngân sách, đầu ra theo schema, FakeClient.

Mọi `LLMError` (kể cả `BudgetExceeded`) nghĩa là: tắt model, chuyển nhập tay.
"""

from . import content
from .budget import Budget, BudgetExceeded, UsageRecord, default_budget, reset_default_budget
from .client import (
    BedrockClient,
    ConverseRequest,
    ConverseResponse,
    LLMAccessDenied,
    LLMClient,
    LLMConfigError,
    LLMError,
    LLMThrottled,
    LLMTimeout,
    LLMConnectionLost,
    LLMUnavailable,
    LLMValidationError,
    ToolUse,
    Usage,
)
from .fake import FakeClient, reply, text_reply, tool_reply, tool_use_block
from .openai_compat import OpenAICompatClient
from .openai_responses import OpenAIResponsesClient
from .routing import RoutingClient, default_client
from .pricing import MODELS, ModelPrice, ModelSpec, compute_cost, cost_usd, get_model, price_for
from .structured import (
    StructuredOutputError,
    StructuredResult,
    build_request,
    inline_refs,
    metered_converse,
    structured_call,
    tool_input_schema,
)

__all__ = [
    "MODELS",
    "OpenAICompatClient",
    "OpenAIResponsesClient",
    "RoutingClient",
    "BedrockClient",
    "Budget",
    "BudgetExceeded",
    "ConverseRequest",
    "ConverseResponse",
    "FakeClient",
    "LLMAccessDenied",
    "LLMClient",
    "LLMConfigError",
    "LLMError",
    "LLMThrottled",
    "LLMTimeout",
    "LLMConnectionLost",
    "LLMUnavailable",
    "LLMValidationError",
    "ModelPrice",
    "ModelSpec",
    "StructuredOutputError",
    "StructuredResult",
    "ToolUse",
    "Usage",
    "UsageRecord",
    "build_request",
    "compute_cost",
    "content",
    "cost_usd",
    "default_budget",
    "default_client",
    "get_model",
    "inline_refs",
    "metered_converse",
    "price_for",
    "reply",
    "reset_default_budget",
    "structured_call",
    "text_reply",
    "tool_input_schema",
    "tool_reply",
    "tool_use_block",
]
