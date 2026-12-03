from collections.abc import Sequence
from uuid import UUID

from app.features.casework.application import (
    confirmed_reads,
    delete_case,
    entity_cleanup,
    graph_reads,
)
from app.features.casework.application.composition import standalone_runtime
from app.features.casework.contracts import (
    ConfirmedCaseCursor,
    ConfirmedCaseDto,
    ConfirmedCasePage,
    ConfirmedEntitySupportDto,
    ConfirmedGraphDto,
    EntitySupportReconciliation,
    ExpiredCaseDeletion,
    OrphanEntityDeletion,
)


async def list_confirmed_cases(
    limit: int = 25,
    after: ConfirmedCaseCursor | None = None,
) -> ConfirmedCasePage:
    async with standalone_runtime() as runtime:
        return await confirmed_reads.list_confirmed_cases(runtime, limit, after)


async def get_confirmed_case(case_id: UUID) -> ConfirmedCaseDto | None:
    async with standalone_runtime() as runtime:
        return await confirmed_reads.read_confirmed_case(runtime, case_id)


async def delete_expired_cases() -> ExpiredCaseDeletion:
    async with standalone_runtime() as runtime:
        return await delete_case.delete_expired_cases(runtime)

async def find_confirmed_bank_account(fingerprint: bytes) -> ConfirmedEntitySupportDto | None:
    async with standalone_runtime() as runtime:
        return await graph_reads.find_confirmed_bank_account(runtime, fingerprint)


async def get_confirmed_entity_support(entity_id: UUID) -> ConfirmedEntitySupportDto | None:
    async with standalone_runtime() as runtime:
        return await graph_reads.read_entity_support(runtime, entity_id)


async def get_confirmed_graph(case_id: UUID) -> ConfirmedGraphDto | None:
    async with standalone_runtime() as runtime:
        return await graph_reads.read_confirmed_graph(runtime, case_id)


async def get_confirmed_graph_for_entity(entity_id: UUID) -> ConfirmedGraphDto | None:
    async with standalone_runtime() as runtime:
        return await graph_reads.read_confirmed_graph_for_entity(runtime, entity_id)


async def reconcile_entity_support(entity_ids: Sequence[UUID]) -> EntitySupportReconciliation:
    async with standalone_runtime() as runtime:
        return await graph_reads.reconcile_entity_support(runtime, entity_ids)


async def delete_orphan_entities(entity_ids: Sequence[UUID]) -> OrphanEntityDeletion:
    async with standalone_runtime() as runtime:
        return await entity_cleanup.delete_orphan_entities(runtime, entity_ids)
