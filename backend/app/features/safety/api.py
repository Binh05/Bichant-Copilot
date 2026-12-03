from app.features.safety import service
from app.features.safety.schemas import (
    ChecklistData,
    ChecklistItem,
    ChecklistScenario,
    ScamCheckRequest,
    ScamCheckResult,
    SourceRefData,
)


def get_emergency_checklist(scenario: ChecklistScenario | None = None) -> ChecklistData:
    return service.build_checklist(scenario)


async def check_scam_message(request: ScamCheckRequest) -> ScamCheckResult:
    return await service.check_message(request)


__all__ = [
    "ChecklistData",
    "ChecklistItem",
    "ChecklistScenario",
    "ScamCheckRequest",
    "ScamCheckResult",
    "SourceRefData",
    "check_scam_message",
    "get_emergency_checklist",
]
