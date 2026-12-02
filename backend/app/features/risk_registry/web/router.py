from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.rate_limit import RateLimiter, get_rate_limiter, limit_public
from app.core.responses import ApiResponse, success_response
from app.features.risk_registry.application import check_account, submit_appeal
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.contracts import RequestIdempotency
from app.features.risk_registry.web.dependencies import (
    appeal_idempotency,
    get_runtime,
    limit_appeal_reference,
    partner_check_principal,
)
from app.features.risk_registry.web.schemas.account_checks import (
    AccountCheckRequest,
    AccountCheckSchema,
)
from app.features.risk_registry.web.schemas.appeals import (
    AppealReceiptSchema,
    AppealRequest,
)

router = APIRouter(tags=["risk-registry"])

RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
LimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]


@router.post(
    "/risk-checks/accounts",
    response_model=ApiResponse[AccountCheckSchema],
    dependencies=[Depends(partner_check_principal)],
)
async def check_account_endpoint(
    request: Request,
    payload: AccountCheckRequest,
    runtime: RuntimeDep,
) -> ApiResponse[AccountCheckSchema]:
    result = await check_account.check_account(runtime, payload.account_number, payload.bank_code)
    return success_response(request, AccountCheckSchema.model_validate(result))


@router.post(
    "/appeals",
    status_code=201,
    response_model=ApiResponse[AppealReceiptSchema],
    dependencies=[Depends(limit_public("appeals:create"))],
)
async def submit_appeal_endpoint(
    request: Request,
    payload: AppealRequest,
    runtime: RuntimeDep,
    limiter: LimiterDep,
    idempotency: Annotated[RequestIdempotency, Depends(appeal_idempotency)],
) -> ApiResponse[AppealReceiptSchema]:
    limit_appeal_reference(limiter, payload.appeal_reference)
    receipt = await submit_appeal.submit_appeal(runtime, payload.to_command(), idempotency)
    return success_response(request, AppealReceiptSchema.model_validate(receipt))
