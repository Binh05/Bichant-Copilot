"""Bảng giá, cách tính tiền và tham số suy luận."""

import logging

import pytest

from giovang_agent.llm import MODELS, LLMConfigError, Usage, compute_cost, cost_usd, get_model, price_for
from giovang_agent.llm.pricing import estimate_max_output_cost, max_price


def test_table_only_has_models_open_for_the_account():
    assert set(MODELS) == {"claude-sonnet-4.6", "claude-haiku-4.5", "kimi-k3", "deepseek-v4.1-flash", "nova-pro", "nova-2-lite",
                           "gpt-6.1-terra"}
    sonnet = MODELS["claude-sonnet-4.6"].price
    assert (sonnet.input_per_mtok, sonnet.output_per_mtok, sonnet.cache_read_per_mtok) == (3.0, 15.0, 0.30)
    assert sonnet.cache_write_per_mtok == pytest.approx(3.75)  # 1.25 x input
    assert MODELS["kimi-k3"].price.cache_write_per_mtok is None


def test_cost_with_cache_tokens():
    usage = Usage(input_tokens=1000, output_tokens=500, cache_read_input_tokens=2000, cache_write_input_tokens=400)
    # 1000*3 + 500*15 + 2000*0.3 + 400*3.75 = 12600 USD / 1e6 token
    assert cost_usd("claude-sonnet-4.6", usage) == pytest.approx(0.0126)


def test_unknown_cache_price_charged_as_input():
    usage = Usage(input_tokens=0, output_tokens=0, cache_write_input_tokens=1_000_000)
    assert cost_usd("kimi-k3", usage) == pytest.approx(3.0)


def test_unknown_alias_uses_highest_rate_and_warns(caplog):
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    with caplog.at_level(logging.WARNING, logger="giovang_agent.llm.pricing"):
        cost = cost_usd("model-moi-chua-co", usage)
    assert cost == pytest.approx(3.0 + 15.0)  # đắt nhất trong bảng
    assert "model-moi-chua-co" in caplog.text
    assert price_for("model-moi-chua-co") == max_price()


def test_estimate_reserves_output_only():
    assert estimate_max_output_cost("claude-haiku-4.5", 2000) == pytest.approx(2000 * 5.0 / 1e6)
    assert compute_cost(MODELS["nova-2-lite"].price, Usage()) == 0


def test_model_id_from_env(monkeypatch):
    spec = get_model("claude-sonnet-4.6")
    assert spec.model_id_env == "GIOVANG_MODEL_ID_CLAUDE_SONNET_4_6"
    monkeypatch.delenv(spec.model_id_env, raising=False)
    with pytest.raises(LLMConfigError):
        spec.model_id()
    monkeypatch.setenv(spec.model_id_env, " fake.model-id ")
    assert spec.model_id() == "fake.model-id"


def test_unknown_alias_cannot_be_called():
    with pytest.raises(LLMConfigError):
        get_model("claude-sonnet-5.5")  # đã bỏ: tài khoản không gọi được


@pytest.mark.parametrize(
    ("alias", "effort", "fields"),
    [
        ("claude-sonnet-4.6", "off", {"thinking": {"type": "disabled"}}),
        ("claude-sonnet-4.6", "low", {"thinking": {"type": "adaptive"}, "output_config": {"effort": "low"}}),
        ("claude-sonnet-4.6", "high", {"thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}}),
        ("kimi-k3", "off", {"reasoning_effort": "none"}),  # Kimi mặc định suy luận ở mức max
        ("kimi-k3", "medium", {"reasoning_effort": "medium"}),
        ("nova-2-lite", "off", {}),
        ("nova-2-lite", "low", {"reasoningConfig": {"type": "enabled", "maxReasoningEffort": "low"}}),
        ("claude-haiku-4.5", "high", {}),  # không cấu hình suy luận
    ],
)
def test_reasoning_fields(alias, effort, fields):
    assert get_model(alias).reasoning_fields(effort) == fields


def test_unknown_effort_rejected():
    with pytest.raises(LLMConfigError):
        get_model("claude-sonnet-4.6").reasoning_fields("max")


def test_default_effort_and_reasoning_headroom(monkeypatch):
    from giovang_agent.llm.structured import build_request

    monkeypatch.setenv("GIOVANG_MODEL_ID_GPT_6_1_TERRA", "gpt-6.1-terra")
    monkeypatch.setenv("GIOVANG_MODEL_ID_DEEPSEEK_V4_1_FLASH", "deepseek")
    msgs = [{"role": "user", "content": [{"text": "hi"}]}]
    terra = build_request(get_model("gpt-6.1-terra"), system="s", messages=msgs, max_tokens=700, temperature=0)
    assert terra.additional_fields == {"reasoning_effort": "medium"}
    assert terra.max_tokens == 700 + 6000 and terra.temperature is None
    off = build_request(get_model("gpt-6.1-terra"), system="s", messages=msgs, max_tokens=700, effort="off")
    assert off.additional_fields == {"reasoning_effort": "none"} and off.max_tokens == 700
    deepseek = build_request(get_model("deepseek-v4.1-flash"), system="s", messages=msgs, max_tokens=700, temperature=0)
    assert deepseek.additional_fields == {"reasoning_effort": "none"} and deepseek.max_tokens == 700
