from uuid import UUID

from app.features.investigation.application.decide_flag import flag_decision
from app.features.investigation.application.flag_views import describe_flags
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import RiskFlagViewDto


async def approve_flag(
    runtime: Runtime,
    flag_id: UUID,
    if_match: str | None,
    reviewer: str,
    review_note: str | None,
) -> RiskFlagViewDto:
    flag = await runtime.registry.approve_flag(flag_decision(flag_id, if_match, reviewer, review_note))
    return (await describe_flags(runtime, [flag]))[0]
