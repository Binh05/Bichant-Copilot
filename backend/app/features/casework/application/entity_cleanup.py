from collections.abc import Sequence
from uuid import UUID

from app.features.casework.application.runtime import Runtime
from app.features.casework.contracts import OrphanEntityDeletion
from app.features.casework.domain.support import ENTITY_QUERY_CHUNK


async def delete_orphan_entities(runtime: Runtime, entity_ids: Sequence[UUID]) -> OrphanEntityDeletion:
    requested = sorted(set(entity_ids))
    deleted: list[UUID] = []
    if requested:
        async with runtime.transaction() as repos:
            for start in range(0, len(requested), ENTITY_QUERY_CHUNK):
                deleted.extend(await repos.entities.delete_orphans(requested[start : start + ENTITY_QUERY_CHUNK]))
    removed = set(deleted)
    return OrphanEntityDeletion(
        deleted_entity_ids=tuple(sorted(removed)),
        skipped_entity_ids=tuple(item for item in requested if item not in removed),
        deleted_count=len(removed),
    )
