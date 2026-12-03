from uuid import UUID

from app.features.investigation.application.errors import require_if_match
from app.features.risk_registry.api import FlagDecisionCommand


def flag_decision(flag_id: UUID, if_match: str | None, reviewer: str, note: str | None) -> FlagDecisionCommand:
    return FlagDecisionCommand(
        flag_id=flag_id,
        if_match=require_if_match(if_match),
        reviewer=reviewer,
        note=note,
    )
