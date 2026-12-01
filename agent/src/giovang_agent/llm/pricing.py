"""Bảng giá và khả năng của từng model, theo bí danh ngắn.

Model id không viết cứng: đọc từ biến môi trường của từng bí danh (xem `ModelSpec.model_id_env`),
ví dụ `GIOVANG_MODEL_ID_CLAUDE_SONNET_5_5`. Id có thể là inference profile (`global.`, `us.`...).

GIÁ CHƯA KIỂM: lấy từ tổng hợp của bên thứ ba cho endpoint global. Phải đối chiếu với trang
giá Amazon Bedrock trước khi mở cho giám khảo. Đơn vị: USD cho một triệu token.
"""

import logging
import os
import re
import threading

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


class ModelSpec(BaseModel):
    """Bí danh, giá và các khả năng Converse ảnh hưởng tới dạng yêu cầu."""

    model_config = ConfigDict(frozen=True)

    alias: str
    price: ModelPrice
    # "tool": bắt gọi đúng công cụ (Claude, Nova theo tài liệu AWS); "any": bắt gọi một công cụ.
    tool_choice: str = Field(default="any", pattern=r"^(tool|any)$")
    tool_result_status: bool = False  # trường `status` của toolResult
    cache_points: bool = False  # khối cachePoint trong Converse

    @property
    def model_id_env(self) -> str:
        return _MODEL_ID_PREFIX + re.sub(r"[^A-Z0-9]", "_", self.alias.upper())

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

# TODO(verify against AWS pricing page): mọi con số dưới đây.
MODELS: dict[str, ModelSpec] = {
    spec.alias: spec
    for spec in (
        ModelSpec(alias="claude-sonnet-5.5", price=_price(2.00, 10.00, 0.10, cache_write=True), **_CLAUDE),
        ModelSpec(alias="claude-haiku-5.5", price=_price(0.10, 0.50, 0.01, cache_write=True), **_CLAUDE),
        ModelSpec(alias="claude-opus-5.5", price=_price(4.00, 20.00, 0.20, cache_write=True), **_CLAUDE),
        # Tài liệu AWS: Converse không hỗ trợ cache tường minh cho model GPT; chọn công cụ cụ thể
        # và `status` của toolResult chỉ ghi cho Claude và Nova. Giá cache chưa rõ.
        ModelSpec(alias="gpt-6.1-terra", price=_price(1.00, 5.00)),
        # Nova: cachePoint trong system và messages, không trong tools. Giá cache chưa rõ.
        ModelSpec(
            alias="nova-2-lite",
            price=_price(0.30, 2.50, cache_write=True),
            tool_choice="tool",
            tool_result_status=True,
            cache_points=True,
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
