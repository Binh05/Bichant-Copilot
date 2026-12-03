import asyncio
import contextvars
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache, partial
from typing import Final

from giovang_agent.llm import (
    Budget,
    LLMClient,
    LLMConfigError,
    OpenAIResponsesClient,
    RoutingClient,
    default_budget,
)

from app.core.config import get_settings

THREAD_NAME_PREFIX: Final = "giovang-model"
CHECKER_USAGE_LOG_NAME: Final = "checker-usage.jsonl"
READ_TIMEOUT_MARGIN_SECONDS: Final = 5.0
MIN_READ_TIMEOUT_SECONDS: Final = 1.0


@lru_cache
def model_executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(
        max_workers=get_settings().ai_max_concurrency,
        thread_name_prefix=THREAD_NAME_PREFIX,
    )


def close_model_executor() -> None:
    if model_executor.cache_info().currsize:
        model_executor().shutdown(wait=False, cancel_futures=True)
    model_executor.cache_clear()


async def run_blocking[ResultT](function: Callable[..., ResultT], /, *args: object, **kwargs: object) -> ResultT:
    context = contextvars.copy_context()
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(model_executor(), partial(context.run, function, *args, **kwargs))


def model_client(timeout_seconds: float) -> LLMClient:
    read_timeout = max(timeout_seconds - READ_TIMEOUT_MARGIN_SECONDS, MIN_READ_TIMEOUT_SECONDS)
    try:
        openai = OpenAIResponsesClient(read_timeout=read_timeout)
    except LLMConfigError:
        return RoutingClient()
    return RoutingClient(openai=openai)


def reader_client() -> LLMClient:
    return model_client(get_settings().vision_timeout_seconds)


def checker_client() -> LLMClient:
    return model_client(get_settings().ai_checker_timeout_seconds)


def agent_client() -> LLMClient:
    return model_client(get_settings().ai_agent_timeout_seconds)


@lru_cache
def checker_budget() -> Budget:
    shared = default_budget()
    return Budget(
        daily_usd=get_settings().scam_check_daily_budget_usd,
        max_calls_per_case=shared.max_calls_per_case,
        log_path=shared.log_path.with_name(CHECKER_USAGE_LOG_NAME),
    )
