from fastapi import APIRouter, Depends, Request

from app.core.rate_limit import limit_public
from app.core.responses import ApiResponse, success_response
from app.features.safety import service
from app.features.safety.schemas import (
    ChecklistData,
    ChecklistScenario,
    ScamCheckRequest,
    ScamCheckResult,
)

router = APIRouter(tags=["safety"])


@router.get(
    "/emergency-checklist",
    response_model=ApiResponse[ChecklistData],
    dependencies=[Depends(limit_public("safety:emergency-checklist"))],
)
async def get_emergency_checklist(
    request: Request,
    scenario: ChecklistScenario | None = None,
) -> ApiResponse[ChecklistData]:
    return success_response(request, service.build_checklist(scenario))


@router.post(
    "/scam-checks/message",
    response_model=ApiResponse[ScamCheckResult],
    dependencies=[Depends(limit_public("safety:scam-check"))],
)
async def check_scam_message(
    request: Request,
    payload: ScamCheckRequest,
) -> ApiResponse[ScamCheckResult]:
    return success_response(request, service.check_message(payload))
