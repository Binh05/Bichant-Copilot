from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session_maker
from app.core.security import entity_fingerprint
from app.features.casework.application.runtime import Runtime
from app.features.casework.infrastructure.agent_documents import LibraryDocumentWriter
from app.features.casework.infrastructure.agent_plan import LibraryActionPlanner
from app.features.casework.infrastructure.agent_questions import LibraryQuestionChooser
from app.features.casework.infrastructure.tokens import HmacTokenIssuer
from app.features.casework.infrastructure.transaction_scope import SqlTransactionScope
from app.platform.llm.client import get_vision_reader
from app.platform.pdf.renderer import get_pdf_renderer
from app.platform.storage.local import get_file_storage


def build_sql_runtime(session: AsyncSession) -> Runtime:
    return Runtime(
        transaction=SqlTransactionScope(session),
        storage=get_file_storage(),
        vision=get_vision_reader(),
        pdf=get_pdf_renderer(),
        tokens=HmacTokenIssuer(),
        fingerprint=entity_fingerprint,
        planner=LibraryActionPlanner(),
        writer=LibraryDocumentWriter(),
        chooser=LibraryQuestionChooser(),
    )


@asynccontextmanager
async def standalone_runtime() -> AsyncIterator[Runtime]:
    async with get_session_maker()() as session:
        yield build_sql_runtime(session)
