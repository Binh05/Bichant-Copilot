from collections.abc import Sequence
from uuid import UUID

from app.features.investigation.application.mapping import to_flag_view
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import RiskFlagViewDto
from app.features.risk_registry.api import RiskFlagDto


async def describe_flags(runtime: Runtime, flags: Sequence[RiskFlagDto]) -> tuple[RiskFlagViewDto, ...]:
    entity_ids = list(dict.fromkeys(flag.entity_id for flag in flags))
    described: dict[UUID, tuple[str, str]] = {}
    if entity_ids:
        reconciliation = await runtime.casework.entity_support(entity_ids)
        described = {item.entity_id: (item.entity_type, item.masked_value) for item in reconciliation.supported}
    return tuple(to_flag_view(flag, described) for flag in flags)
