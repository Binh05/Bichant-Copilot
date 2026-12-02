import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.core.exceptions import AppException
from app.platform.storage.base import FileStorage

logger = logging.getLogger("app.casework")


class StagedObjects:
    def __init__(self, storage: FileStorage) -> None:
        self._storage = storage
        self._keys: list[str] = []

    async def put(self, prefix: str, data: bytes, extension: str) -> str:
        key = await self._storage.put(prefix, data, extension)
        self._keys.append(key)
        return key

    async def discard(self) -> None:
        for key in reversed(self._keys):
            try:
                await self._storage.delete(key)
            except AppException as exc:
                logger.error("Staged object cleanup failed", extra={"error_code": exc.code.value})
        self._keys.clear()


@asynccontextmanager
async def staged_objects(storage: FileStorage) -> AsyncIterator[StagedObjects]:
    staged = StagedObjects(storage)
    try:
        yield staged
    except (Exception, asyncio.CancelledError):
        await asyncio.shield(staged.discard())
        raise
