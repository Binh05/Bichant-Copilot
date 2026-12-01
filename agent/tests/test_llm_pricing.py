"""Bảng giá và cách tính tiền."""

import logging

import pytest

from giovang_agent.llm import MODELS, LLMConfigError, Usage, compute_cost, cost_usd, get_model, price_for
from giovang_agent.llm.pricing import estimate_max_output_cost, max_price


def test_table_has_starting_aliases():
    assert set(MODELS) == {"claude-sonnet-5.5", "claude-haiku-5.5", "claude-opus-5.5", "gpt-6.1-terra", "nova-2-lite"}
    sonnet = MODELS["claude-sonnet-5.5"].price
    assert (sonnet.input_per_mtok, sonnet.output_per_mtok, sonnet.cache_read_per_mtok) == (2.0, 10.0, 0.10)
    assert sonnet.cache_write_per_mtok == pytest.approx(2.5)  # 1.25 x input
    assert MODELS["gpt-6.1-terra"].price.cache_write_per_mtok is None


def test_cost_with_cache_tokens():
    usage = Usage(input_tokens=1000, output_tokens=500, cache_read_input_tokens=2000, cache_write_input_tokens=400)
    # 1000*2 + 500*10 + 2000*0.1 + 400*2.5 = 8200 USD / 1e6 token
    assert cost_usd("claude-sonnet-5.5", usage) == pytest.approx(0.0082)


def test_unknown_cache_price_charged_as_input():
    usage = Usage(input_tokens=0, output_tokens=0, cache_read_input_tokens=1_000_000)
    assert cost_usd("gpt-6.1-terra", usage) == pytest.approx(1.0)


def test_unknown_alias_uses_highest_rate_and_warns(caplog):
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    with caplog.at_level(logging.WARNING, logger="giovang_agent.llm.pricing"):
        cost = cost_usd("model-moi-chua-co", usage)
    assert cost == pytest.approx(4.0 + 20.0)  # đắt nhất: opus
    assert "model-moi-chua-co" in caplog.text
    assert price_for("model-moi-chua-co") == max_price()


def test_estimate_reserves_output_only():
    assert estimate_max_output_cost("claude-haiku-5.5", 2000) == pytest.approx(2000 * 0.5 / 1e6)
    assert compute_cost(MODELS["nova-2-lite"].price, Usage()) == 0


def test_model_id_from_env(monkeypatch):
    spec = get_model("claude-sonnet-5.5")
    assert spec.model_id_env == "GIOVANG_MODEL_ID_CLAUDE_SONNET_5_5"
    monkeypatch.delenv(spec.model_id_env, raising=False)
    with pytest.raises(LLMConfigError):
        spec.model_id()
    monkeypatch.setenv(spec.model_id_env, " fake.model-id ")
    assert spec.model_id() == "fake.model-id"


def test_unknown_alias_cannot_be_called():
    with pytest.raises(LLMConfigError):
        get_model("gpt-7")
