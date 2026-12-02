"""Bảng giá và khả năng của từng model, theo bí danh ngắn.

Model id không viết cứng: đọc từ biến môi trường của từng bí danh (xem `ModelSpec.model_id_env`),
ví dụ `GIOVANG_MODEL_ID_CLAUDE_SONNET_4_6`. Id có thể là inference profile (`global.`, `us.`...).

Chỉ giữ model đã gọi thử được trên tài khoản của nhóm (01/12/2026). Đơn vị: USD cho một triệu token.
"""

import logging
import os
import re
import threading

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .client import LLMConfigError, Usage

logger = logging.getLogger(__name__)

CACHE_WRITE_MULTIPLIER = 1.25
_MODEL_ID_PREFIX = "GIOVANG_MODEL_ID_"


class ModelPrice(BaseModel):
    """`None` ở giá cache: chưa rõ giá. Token cache khi đó bị tính theo giá input (an toàn hơn)."""

    model_config = ConfigDict(frozen=True)

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    cache_read_per_mtok: float | None = Field(default=None, ge=0)
    cache_write_per_mtok: float | None = Field(default=None, ge=0)


Effort = Literal["off", "low", "medium", "high"]
EFFORTS: tuple[str, ...] = ("off", "low", "medium", "high")
# Token suy luận tính vào giới hạn output (Responses API, Claude). Cộng thêm khi bật suy luận để câu trả lời
# không bị cắt; trần chi tiêu giữ chỗ theo giới hạn đã cộng.
REASONING_HEADROOM: dict[str, int] = {"off": 0, "low": 2000, "medium": 6000, "high": 16000}


class ModelSpec(BaseModel):
    """Bí danh, giá và các khả năng Converse ảnh hưởng tới dạng yêu cầu."""

    model_config = ConfigDict(frozen=True)

    alias: str
    price: ModelPrice
    # "tool": bắt gọi đúng công cụ (Claude, Nova theo tài liệu AWS); "any": bắt gọi một công cụ.
    tool_choice: str = Field(default="any", pattern=r"^(tool|any)$")
    tool_result_status: bool = False  # trường `status` của toolResult
    cache_points: bool = False  # khối cachePoint trong Converse
    # Cách bật suy luận qua `additionalModelRequestFields`:
    # - "claude_adaptive": `thinking.type=adaptive` + `output_config.effort` (Claude 4.6 trở lên)
    # - "kimi": `reasoning_effort`, mặc định của model là `max` nên luôn phải đặt
    # - "nova": `reasoningConfig`
    reasoning: Literal["claude_adaptive", "kimi", "nova", "openai_effort"] | None = None
    provider: Literal["bedrock", "deepinfra", "openai"] = "bedrock"
    accepts_temperature: bool = True  # Kimi K3 từ chối tham số nhiệt độ
    # Mức suy luận khi người gọi không chỉ định (`effort=None`). DeepSeek đo tốt nhất khi tắt.
    default_effort: Effort = "off"
    # Claude không cho ép gọi một công cụ cụ thể khi đang suy luận.
    forced_tool_blocks_reasoning: bool = False
    # Kimi trên Converse lỗi nếu lượt trước còn khối suy luận: phải bỏ đi trước khi gửi lại.
    strip_reasoning_history: bool = False
    min_max_tokens: int = Field(default=1, ge=1)

    @property
    def model_id_env(self) -> str:
        return _MODEL_ID_PREFIX + re.sub(r"[^A-Z0-9]", "_", self.alias.upper())

    def reasoning_fields(self, effort: str) -> dict:
        """Tham số suy luận cho mức `effort`. Rỗng khi model không có chế độ này."""
        if effort not in EFFORTS:
            raise LLMConfigError(f"mức suy luận lạ: {effort!r} (có: {', '.join(EFFORTS)})")
        if self.reasoning == "claude_adaptive":  # Sonnet 4.6: mặc định tắt, `disabled` được nhận
            if effort == "off":
                return {"thinking": {"type": "disabled"}}
            return {"thinking": {"type": "adaptive"}, "output_config": {"effort": effort}}
        if self.reasoning in ("kimi", "openai_effort"):  # `reasoning_effort`; "none" tắt suy luận
            return {"reasoning_effort": "none" if effort == "off" else effort}
        if self.reasoning == "nova" and effort != "off":
            return {"reasoningConfig": {"type": "enabled", "maxReasoningEffort": effort}}
        return {}

    def model_id(self) -> str:
        value = os.environ.get(self.model_id_env, "").strip()
        if not value:
            raise LLMConfigError(f"chưa đặt {self.model_id_env} cho model {self.alias}")
        return value


def _price(inp: float, out: float, cache_read: float | None = None, *, cache_write: bool = False) -> ModelPrice:
    return ModelPrice(
        input_per_mtok=inp,
        output_per_mtok=out,
        cache_read_per_mtok=cache_read,
        cache_write_per_mtok=round(inp * CACHE_WRITE_MULTIPLIER, 6) if cache_write else None,
    )


_CLAUDE = {"tool_choice": "tool", "tool_result_status": True, "cache_points": True}
_CLAUDE_THINKING = {**_CLAUDE, "reasoning": "claude_adaptive", "forced_tool_blocks_reasoning": True}

# Giá Kimi K3 lấy từ model card của AWS; các giá khác lấy từ bảng tổng hợp, cần đối chiếu
# trang giá Amazon Bedrock trước khi mở cho giám khảo.
MODELS: dict[str, ModelSpec] = {
    spec.alias: spec
    for spec in (
        ModelSpec(alias="claude-sonnet-4.6", price=_price(3.00, 15.00, 0.30, cache_write=True), **_CLAUDE_THINKING),
        ModelSpec(alias="claude-haiku-4.5", price=_price(1.00, 5.00, 0.10, cache_write=True), **_CLAUDE),
        ModelSpec(
            alias="kimi-k3",  # AWS model card: 3,00 / 15,00 / đọc cache 0,30
            price=_price(3.00, 15.00, 0.30),
            reasoning="kimi",
            strip_reasoning_history=True,
            min_max_tokens=16,
            accepts_temperature=False,
        ),
        ModelSpec(
            alias="deepseek-v4.1-flash",  # DeepInfra, model nhận ảnh. Giá niêm yết; đang khuyến mãi 51%
            price=_price(0.20, 0.60, 0.006),
            provider="deepinfra",
            reasoning="openai_effort",
            tool_choice="tool",
        ),
        # OpenAI Responses API. Giá: https://developers.openai.com/api/docs/models/gpt-6.1-terra (02/12/2026):
        # input 1,00 / output 5,00 / đọc cache 0,05 / ghi cache 1,25 (giữ 30 phút).
        ModelSpec(
            alias="gpt-6.1-terra",
            price=_price(1.00, 5.00, 0.05, cache_write=True),
            provider="openai",
            reasoning="openai_effort",
            tool_choice="tool",
            accepts_temperature=False,
            default_effort="medium",
        ),
        ModelSpec(alias="nova-pro", price=_price(0.80, 3.20), tool_choice="tool", tool_result_status=True),
        # Nova: cachePoint trong system và messages, không trong tools. Giá cache chưa rõ.
        ModelSpec(
            alias="nova-2-lite",
            price=_price(0.30, 2.50, cache_write=True),
            tool_choice="tool",
            tool_result_status=True,
            cache_points=True,
            reasoning="nova",
        ),
    )
}

_warned: set[str] = set()
_warned_lock = threading.Lock()


def _warn_once(key: str, message: str, *args: object) -> None:
    with _warned_lock:
        if key in _warned:
            return
        _warned.add(key)
    logger.warning(message, *args)


def max_price() -> ModelPrice:
    """Giá cao nhất của từng loại token trong bảng, dùng cho model lạ."""
    prices = [s.price for s in MODELS.values()]
    top_input = max(p.input_per_mtok for p in prices)
    return ModelPrice(
        input_per_mtok=top_input,
        output_per_mtok=max(p.output_per_mtok for p in prices),
        cache_read_per_mtok=max(p.cache_read_per_mtok or p.input_per_mtok for p in prices),
        cache_write_per_mtok=max(p.cache_write_per_mtok or p.input_per_mtok for p in prices),
    )


def price_for(alias: str) -> ModelPrice:
    """Giá theo bí danh. Bí danh lạ không làm hỏng việc tính tiền: tính theo giá cao nhất."""
    spec = MODELS.get(alias)
    if spec is not None:
        return spec.price
    _warn_once(alias, "model %r không có trong bảng giá: tính theo giá cao nhất", alias)
    return max_price()


def compute_cost(price: ModelPrice, usage: Usage) -> float:
    """USD của một lần gọi. Bedrock tính `inputTokens` không gồm token cache."""
    cache_read = price.cache_read_per_mtok if price.cache_read_per_mtok is not None else price.input_per_mtok
    cache_write = price.cache_write_per_mtok if price.cache_write_per_mtok is not None else price.input_per_mtok
    total = (
        usage.input_tokens * price.input_per_mtok
        + usage.output_tokens * price.output_per_mtok
        + usage.cache_read_input_tokens * cache_read
        + usage.cache_write_input_tokens * cache_write
    )
    return round(total / 1_000_000, 8)


def cost_usd(alias: str, usage: Usage) -> float:
    return compute_cost(price_for(alias), usage)


def estimate_max_output_cost(alias: str, max_tokens: int) -> float:
    """Tiền tối đa cho phần output, dùng để giữ chỗ ngân sách trước khi gọi."""
    return round(max_tokens * price_for(alias).output_per_mtok / 1_000_000, 8)


def get_model(alias: str) -> ModelSpec:
    spec = MODELS.get(alias)
    if spec is None:
        known = ", ".join(sorted(MODELS))
        raise LLMConfigError(f"bí danh model lạ: {alias!r} (có: {known})")
    return spec
