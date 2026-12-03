from collections.abc import Iterator
from pathlib import Path

import pytest
from giovang_agent.llm import reset_default_budget

from app.platform.llm.runner import checker_budget, close_model_executor

MODEL_ENVIRONMENT = {"GIOVANG_MODEL_ID_GPT_6_1_TERRA": "gpt-6.1-terra"}
CLEARED_ENVIRONMENT = (
    "OPENAI_API_KEY",
    "DEEPINFRA_API_KEY",
    "AWS_BEARER_TOKEN_BEDROCK",
    "GIOVANG_READER_MODEL",
    "GIOVANG_AGENT_MODEL",
    "GIOVANG_CHECKER_MODEL",
    "GIOVANG_DAILY_BUDGET_USD",
    "GIOVANG_MAX_CALLS_PER_CASE",
)


@pytest.fixture(autouse=True)
def isolated_model_usage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    usage_log = tmp_path / "giovang-usage.jsonl"
    monkeypatch.setenv("GIOVANG_USAGE_LOG", str(usage_log))
    for name, value in MODEL_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    for name in CLEARED_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    reset_default_budget()
    checker_budget.cache_clear()
    yield usage_log
    reset_default_budget()
    checker_budget.cache_clear()
    close_model_executor()
