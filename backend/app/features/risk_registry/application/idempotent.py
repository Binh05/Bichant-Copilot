from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import TypeAdapter

from app.features.risk_registry.application.ports import Repositories
from app.features.risk_registry.contracts import RequestIdempotency


async def run_idempotent[ResultT](
    repos: Repositories,
    context: RequestIdempotency,
    payload: Any,
    result_type: type[ResultT],
    status_code: int,
    produce: Callable[[], Awaitable[ResultT]],
) -> ResultT:
    claim = await repos.idempotency.claim(
        principal=context.principal,
        method=context.method,
        path=context.path,
        key=context.key,
        payload=payload,
    )
    adapter = TypeAdapter(result_type)
    if claim.replay is not None:
        return adapter.validate_python(claim.replay.body)
    value = await produce()
    await repos.idempotency.record(claim, status_code, adapter.dump_python(value, mode="json"))
    return value
