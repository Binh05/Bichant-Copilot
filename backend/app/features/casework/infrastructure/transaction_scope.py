from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.ports import Repositories
from app.features.casework.infrastructure.repositories.action_items import (
    SqlActionItemRepository,
)
from app.features.casework.infrastructure.repositories.cases import SqlCaseRepository
from app.features.casework.infrastructure.repositories.documents import (
    SqlDocumentRepository,
)
from app.features.casework.infrastructure.repositories.entities import (
    SqlEntityRepository,
)
from app.features.casework.infrastructure.repositories.evidence import (
    SqlEvidenceRepository,
)
from app.features.casework.infrastructure.repositories.fields import SqlFieldRepository
from app.features.casework.infrastructure.repositories.follow_ups import (
    SqlQuestionRepository,
)
from app.features.casework.infrastructure.repositories.graph import SqlGraphRepository
from app.features.casework.infrastructure.repositories.idempotency import SqlIdempotency
from app.features.casework.infrastructure.repositories.transactions import (
    SqlTransactionRepository,
)


def build_repositories(session: AsyncSession) -> Repositories:
    return Repositories(
        cases=SqlCaseRepository(session),
        evidence=SqlEvidenceRepository(session),
        fields=SqlFieldRepository(session),
        transactions=SqlTransactionRepository(session),
        questions=SqlQuestionRepository(session),
        action_items=SqlActionItemRepository(session),
        documents=SqlDocumentRepository(session),
        entities=SqlEntityRepository(session),
        graph=SqlGraphRepository(session),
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
