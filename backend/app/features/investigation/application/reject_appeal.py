from uuid import UUID

from app.features.investigation.application.decide_appeal import appeal_decision
from app.features.investigation.application.mapping import to_appeal_view
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import AppealViewDto


async def reject_appeal(
    runtime: Runtime,
    appeal_id: UUID,
    if_match: str | None,
    reviewer: str,
    resolution_note: str,
) -> AppealViewDto:
    appeal = await runtime.registry.reject_appeal(appeal_decision(appeal_id, if_match, reviewer, resolution_note))
    return to_appeal_view(appeal)
