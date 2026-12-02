from uuid import UUID

from app.features.investigation.application.errors import require_if_match
from app.features.risk_registry.api import AppealDecisionCommand


def appeal_decision(appeal_id: UUID, if_match: str | None, reviewer: str, note: str) -> AppealDecisionCommand:
    return AppealDecisionCommand(
        appeal_id=appeal_id,
        if_match=require_if_match(if_match),
        reviewer=reviewer,
        resolution_note=note,
    )
