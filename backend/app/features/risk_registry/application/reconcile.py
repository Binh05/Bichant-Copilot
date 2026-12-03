from collections.abc import Sequence
from uuid import UUID

from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.contracts import RiskReconciliationDto
from app.features.risk_registry.domain.flag_policy import revoke_unsupported

ENTITY_CHUNK = 500


def _chunks(items: Sequence[UUID]) -> list[Sequence[UUID]]:
    return [items[start : start + ENTITY_CHUNK] for start in range(0, len(items), ENTITY_CHUNK)]


async def reconcile_deleted_entities(runtime: Runtime, entity_ids: Sequence[UUID]) -> RiskReconciliationDto:
    ordered = tuple(dict.fromkeys(entity_ids))
    if not ordered:
        return RiskReconciliationDto(revoked_flag_ids=(), orphan_entity_ids=())
    unsupported: list[UUID] = []
    for chunk in _chunks(ordered):
        unsupported.extend((await runtime.support.reconcile(chunk)).unsupported_entity_ids)
    if not unsupported:
        return RiskReconciliationDto(revoked_flag_ids=(), orphan_entity_ids=())
    now = runtime.now()
    revoked: list[UUID] = []
    orphans: list[UUID] = []
    async with runtime.transaction() as repos:
        for chunk in _chunks(unsupported):
            for flag in await repos.flags.approved_for_entities(chunk):
                await repos.flags.save(revoke_unsupported(flag, now))
                revoked.append(flag.id)
            retained = await repos.flags.entity_ids_with_flags(chunk)
            orphans.extend(entity_id for entity_id in chunk if entity_id not in retained)
    return RiskReconciliationDto(revoked_flag_ids=tuple(revoked), orphan_entity_ids=tuple(orphans))
