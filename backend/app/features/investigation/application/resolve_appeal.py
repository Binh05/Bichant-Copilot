from uuid import UUID

from app.features.investigation.application.decide_appeal import appeal_decision
from app.features.investigation.application.flag_views import describe_flags
from app.features.investigation.application.mapping import to_appeal_view
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import AppealResolutionViewDto


async def resolve_appeal(
    runtime: Runtime,
    appeal_id: UUID,
    if_match: str | None,
    reviewer: str,
    resolution_note: str,
) -> AppealResolutionViewDto:
    resolution = await runtime.registry.resolve_appeal(
        appeal_decision(appeal_id, if_match, reviewer, resolution_note)
    )
    flags = await describe_flags(runtime, [] if resolution.flag is None else [resolution.flag])
    return AppealResolutionViewDto(
        appeal=to_appeal_view(resolution.appeal),
        flag=flags[0] if flags else None,
    )
