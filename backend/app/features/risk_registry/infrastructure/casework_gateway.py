from collections.abc import Sequence
from uuid import UUID

from app.features.casework.api import (
    ConfirmedEntitySupportDto,
    find_confirmed_bank_account,
    get_confirmed_entity_support,
    reconcile_entity_support,
)
from app.features.risk_registry.application.ports import (
    EntitySupport,
    SupportReconciliation,
)


def to_support(dto: ConfirmedEntitySupportDto) -> EntitySupport:
    return EntitySupport(
        entity_id=dto.entity_id,
        supporting_case_count=dto.supporting_case_count,
        recipient_case_count=dto.recipient_case_count,
    )


class CaseworkSupportGateway:
    async def find_bank_account(self, fingerprint: bytes) -> EntitySupport | None:
        dto = await find_confirmed_bank_account(fingerprint)
        return None if dto is None else to_support(dto)

    async def entity_support(self, entity_id: UUID) -> EntitySupport | None:
        dto = await get_confirmed_entity_support(entity_id)
        return None if dto is None else to_support(dto)

    async def reconcile(self, entity_ids: Sequence[UUID]) -> SupportReconciliation:
        result = await reconcile_entity_support(entity_ids)
        return SupportReconciliation(
            supported=tuple(to_support(dto) for dto in result.supported),
            unsupported_entity_ids=result.unsupported_entity_ids,
        )
