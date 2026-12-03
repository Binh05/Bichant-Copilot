from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, ErrorCode
from app.features.risk_registry.application.ports import Repositories
from app.features.risk_registry.infrastructure.repositories.appeals import (
    SqlAppealRepository,
)
from app.features.risk_registry.infrastructure.repositories.flags import (
    SqlFlagRepository,
)
from app.features.risk_registry.infrastructure.repositories.idempotency import (
    SqlIdempotency,
)


def build_repositories(session: AsyncSession) -> Repositories:
    return Repositories(
        flags=SqlFlagRepository(session),
        appeals=SqlAppealRepository(session),
        idempotency=SqlIdempotency(session),
    )


class SqlTransactionScope:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> AbstractAsyncContextManager[Repositories]:
        return self._open()

    @asynccontextmanager
    async def _open(self) -> AsyncIterator[Repositories]:
        try:
            async with self._session.begin():
                yield build_repositories(self._session)
        except SQLAlchemyError as exc:
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE) from exc
