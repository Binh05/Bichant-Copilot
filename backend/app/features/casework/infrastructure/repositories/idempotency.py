from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.idempotency import (
    IdempotencyClaim,
    claim_idempotency,
    record_idempotent_response,
)


class SqlIdempotency:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def claim(
        self,
        *,
        principal: str,
        method: str,
        path: str,
        key: str,
        payload: Any,
    ) -> IdempotencyClaim:
        return await claim_idempotency(
            self._session,
            principal=principal,
            method=method,
            path=path,
            key=key,
            payload=payload,
        )

    async def record(self, claim: IdempotencyClaim, status_code: int, body: Any) -> None:
        await record_idempotent_response(self._session, claim, status_code, body)
