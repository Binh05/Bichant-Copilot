from collections.abc import Sequence
from uuid import UUID

from app.features.casework.api import (
    ConfirmedCaseCursor,
    ConfirmedCaseDto,
    ConfirmedCasePage,
    ConfirmedGraphDto,
    EntitySupportReconciliation,
    get_confirmed_case,
    get_confirmed_graph,
    get_confirmed_graph_for_entity,
    list_confirmed_cases,
    reconcile_entity_support,
)


class CaseworkGateway:
    async def confirmed_page(self, limit: int, after: ConfirmedCaseCursor | None) -> ConfirmedCasePage:
        return await list_confirmed_cases(limit, after)

    async def confirmed_case(self, case_id: UUID) -> ConfirmedCaseDto | None:
        return await get_confirmed_case(case_id)

    async def confirmed_graph(self, case_id: UUID) -> ConfirmedGraphDto | None:
        return await get_confirmed_graph(case_id)

    async def confirmed_graph_for_entity(self, entity_id: UUID) -> ConfirmedGraphDto | None:
        return await get_confirmed_graph_for_entity(entity_id)

    async def entity_support(self, entity_ids: Sequence[UUID]) -> EntitySupportReconciliation:
        return await reconcile_entity_support(entity_ids)
