from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import TypeAdapter

from app.core.idempotency import IdempotencyClaim
from app.features.casework.application.commands import IdempotencyContext
from app.features.casework.application.ports import Repositories


async def claim_key(repos: Repositories, context: IdempotencyContext, payload: Any) -> IdempotencyClaim:
    return await repos.idempotency.claim(
        principal=context.principal,
        method=context.method,
        path=context.path,
        key=context.key,
        payload=payload,
    )


def replayed[ResultT](claim: IdempotencyClaim, result_type: type[ResultT]) -> ResultT | None:
    if claim.replay is None:
        return None
    return TypeAdapter(result_type).validate_python(claim.replay.body)


async def run_idempotent[ResultT](
    repos: Repositories,
    context: IdempotencyContext,
    payload: Any,
    result_type: type[ResultT],
    status_code: int,
    produce: Callable[[], Awaitable[ResultT]],
) -> ResultT:
    claim = await claim_key(repos, context, payload)
    previous = replayed(claim, result_type)
    if previous is not None:
        return previous
    value = await produce()
    await repos.idempotency.record(
        claim,
        status_code,
        TypeAdapter(result_type).dump_python(value, mode="json"),
    )
    return value
