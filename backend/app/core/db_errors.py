from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import TracebackType

from app.core.exceptions import AppException, ErrorCode

_DATABASE_DRIVER_PACKAGES = ("sqlalchemy", "asyncpg")


def _raised_within_database_driver(traceback: TracebackType | None) -> bool:
    while traceback is not None:
        module = traceback.tb_frame.f_globals.get("__name__", "")
        if module.split(".", 1)[0] in _DATABASE_DRIVER_PACKAGES:
            return True
        traceback = traceback.tb_next
    return False


def is_database_connection_failure(exc: BaseException) -> bool:
    return isinstance(exc, OSError) and _raised_within_database_driver(exc.__traceback__)


@asynccontextmanager
async def database_connection_boundary() -> AsyncIterator[None]:
    try:
        yield
    except OSError as exc:
        if is_database_connection_failure(exc):
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE) from exc
        raise
