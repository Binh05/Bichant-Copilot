from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import StringConstraints

from app.core.responses import ApiResponse, success_response
from app.core.security import Principal
from app.features.investigation.application import (
    approve_flag,
    build_brief,
    create_flag,
    list_appeals,
    list_flags,
    list_queue,
    read_case,
    read_component,
    reject_appeal,
    reject_flag,
    resolve_appeal,
    revoke_flag,
)
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import IdempotencyInput
from app.features.investigation.web.dependencies import (
    IfMatchHeader,
    appeal_reviewer,
    console_reader,
    etag_setter,
    flag_idempotency,
    get_runtime,
    risk_reviewer,
)
from app.features.investigation.web.schemas.appeals import (
    AppealDecisionRequest,
    AppealPageSchema,
    AppealResolutionSchema,
    AppealSchema,
)
from app.features.investigation.web.schemas.case_detail import CaseDetailSchema
from app.features.investigation.web.schemas.component import (
    BriefRequest,
    BriefSchema,
    ComponentSchema,
)
from app.features.investigation.web.schemas.queue import QueuePageSchema
from app.features.investigation.web.schemas.risk_flags import (
    ApproveRiskFlagRequest,
    CreateRiskFlagRequest,
    ReasonRequest,
    RiskFlagPageSchema,
    RiskFlagSchema,
)

router = APIRouter(tags=["investigation"])

RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
ReaderDep = Annotated[Principal, Depends(console_reader)]
RiskReviewerDep = Annotated[Principal, Depends(risk_reviewer)]
AppealReviewerDep = Annotated[Principal, Depends(appeal_reviewer)]
EtagDep = Annotated[Callable[[str], None], Depends(etag_setter)]
StatusQuery = Annotated[str | None, Query(max_length=32)]
CursorQuery = Annotated[str | None, Query(max_length=2048)]
LimitQuery = Annotated[int, Query(ge=1, le=100)]
StatusListQuery = Annotated[list[Annotated[str, StringConstraints(max_length=256)]] | None, Query(max_length=20)]


@router.get("/console/cases", response_model=ApiResponse[QueuePageSchema])
async def list_queue_endpoint(
    request: Request,
    _: ReaderDep,
    runtime: RuntimeDep,
    status: StatusListQuery = None,
    min_urgent_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = 25,
) -> ApiResponse[QueuePageSchema]:
    page = await list_queue.list_queue(runtime, status, min_urgent_score, cursor, limit)
    return success_response(request, QueuePageSchema.model_validate(page))


@router.get("/console/cases/{case_id}", response_model=ApiResponse[CaseDetailSchema])
async def read_case_endpoint(
    request: Request,
    case_id: UUID,
    _: ReaderDep,
    runtime: RuntimeDep,
) -> ApiResponse[CaseDetailSchema]:
    detail = await read_case.read_case(runtime, case_id)
    return success_response(request, CaseDetailSchema.model_validate(detail))


@router.get("/console/cases/{case_id}/component", response_model=ApiResponse[ComponentSchema])
async def read_component_endpoint(
    request: Request,
    case_id: UUID,
    _: ReaderDep,
    runtime: RuntimeDep,
) -> ApiResponse[ComponentSchema]:
    component = await read_component.read_component(runtime, case_id)
    return success_response(request, ComponentSchema.model_validate(component))


@router.post("/console/cases/{case_id}/component/brief", response_model=ApiResponse[BriefSchema])
async def build_brief_endpoint(
    request: Request,
    case_id: UUID,
    payload: BriefRequest,
    _: ReaderDep,
    runtime: RuntimeDep,
) -> ApiResponse[BriefSchema]:
    brief = await build_brief.build_brief(runtime, case_id, payload.component_version)
    return success_response(request, BriefSchema.model_validate(brief))


@router.get("/console/risk-flags", response_model=ApiResponse[RiskFlagPageSchema])
async def list_flags_endpoint(
    request: Request,
    _: RiskReviewerDep,
    runtime: RuntimeDep,
    status: StatusQuery = None,
    risk_level: StatusQuery = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = 25,
) -> ApiResponse[RiskFlagPageSchema]:
    page = await list_flags.list_flags(runtime, status, risk_level, cursor, limit)
    return success_response(request, RiskFlagPageSchema.model_validate(page))


@router.post("/console/risk-flags", status_code=201, response_model=ApiResponse[RiskFlagSchema])
async def create_flag_endpoint(
    request: Request,
    principal: RiskReviewerDep,
    payload: CreateRiskFlagRequest,
    runtime: RuntimeDep,
    idempotency: Annotated[IdempotencyInput, Depends(flag_idempotency)],
    set_etag: EtagDep,
) -> ApiResponse[RiskFlagSchema]:
    flag = await create_flag.create_flag(runtime, payload.to_input(), principal.key_id, idempotency)
    set_etag(flag.etag)
    return success_response(request, RiskFlagSchema.model_validate(flag))


@router.post("/console/risk-flags/{flag_id}/approve", response_model=ApiResponse[RiskFlagSchema])
async def approve_flag_endpoint(
    request: Request,
    flag_id: UUID,
    principal: RiskReviewerDep,
    payload: ApproveRiskFlagRequest,
    runtime: RuntimeDep,
    set_etag: EtagDep,
    if_match: IfMatchHeader = None,
) -> ApiResponse[RiskFlagSchema]:
    flag = await approve_flag.approve_flag(runtime, flag_id, if_match, principal.key_id, payload.review_note)
    set_etag(flag.etag)
    return success_response(request, RiskFlagSchema.model_validate(flag))


@router.post("/console/risk-flags/{flag_id}/reject", response_model=ApiResponse[RiskFlagSchema])
async def reject_flag_endpoint(
    request: Request,
    flag_id: UUID,
    principal: RiskReviewerDep,
    payload: ReasonRequest,
    runtime: RuntimeDep,
    set_etag: EtagDep,
    if_match: IfMatchHeader = None,
) -> ApiResponse[RiskFlagSchema]:
    flag = await reject_flag.reject_flag(runtime, flag_id, if_match, principal.key_id, payload.reason)
    set_etag(flag.etag)
    return success_response(request, RiskFlagSchema.model_validate(flag))


@router.post("/console/risk-flags/{flag_id}/revoke", response_model=ApiResponse[RiskFlagSchema])
async def revoke_flag_endpoint(
    request: Request,
    flag_id: UUID,
    principal: RiskReviewerDep,
    payload: ReasonRequest,
    runtime: RuntimeDep,
    set_etag: EtagDep,
    if_match: IfMatchHeader = None,
) -> ApiResponse[RiskFlagSchema]:
    flag = await revoke_flag.revoke_flag(runtime, flag_id, if_match, principal.key_id, payload.reason)
    set_etag(flag.etag)
    return success_response(request, RiskFlagSchema.model_validate(flag))


@router.get("/console/appeals", response_model=ApiResponse[AppealPageSchema])
async def list_appeals_endpoint(
    request: Request,
    _: AppealReviewerDep,
    runtime: RuntimeDep,
    status: StatusQuery = None,
    cursor: CursorQuery = None,
    limit: LimitQuery = 25,
) -> ApiResponse[AppealPageSchema]:
    page = await list_appeals.list_appeals(runtime, status, cursor, limit)
    return success_response(request, AppealPageSchema.model_validate(page))


@router.post("/console/appeals/{appeal_id}/resolve", response_model=ApiResponse[AppealResolutionSchema])
async def resolve_appeal_endpoint(
    request: Request,
    appeal_id: UUID,
    principal: AppealReviewerDep,
    payload: AppealDecisionRequest,
    runtime: RuntimeDep,
    set_etag: EtagDep,
    if_match: IfMatchHeader = None,
) -> ApiResponse[AppealResolutionSchema]:
    resolution = await resolve_appeal.resolve_appeal(
        runtime, appeal_id, if_match, principal.key_id, payload.resolution_note
    )
    set_etag(resolution.appeal.etag)
    return success_response(request, AppealResolutionSchema.model_validate(resolution))


@router.post("/console/appeals/{appeal_id}/reject", response_model=ApiResponse[AppealSchema])
async def reject_appeal_endpoint(
    request: Request,
    appeal_id: UUID,
    principal: AppealReviewerDep,
    payload: AppealDecisionRequest,
    runtime: RuntimeDep,
    set_etag: EtagDep,
    if_match: IfMatchHeader = None,
) -> ApiResponse[AppealSchema]:
    appeal = await reject_appeal.reject_appeal(runtime, appeal_id, if_match, principal.key_id, payload.resolution_note)
    set_etag(appeal.etag)
    return success_response(request, AppealSchema.model_validate(appeal))
