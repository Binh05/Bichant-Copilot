from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session_maker
from app.core.security import entity_fingerprint
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.infrastructure.casework_gateway import (
    CaseworkSupportGateway,
)
from app.features.risk_registry.infrastructure.transaction_scope import (
    SqlTransactionScope,
)


def build_sql_runtime(session: AsyncSession) -> Runtime:
    return Runtime(
        transaction=SqlTransactionScope(session),
        support=CaseworkSupportGateway(),
        fingerprint=entity_fingerprint,
    )


@asynccontextmanager
async def standalone_runtime() -> AsyncIterator[Runtime]:
    async with get_session_maker()() as session:
        yield build_sql_runtime(session)
