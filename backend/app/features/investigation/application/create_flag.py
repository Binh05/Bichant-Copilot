from app.features.investigation.application.flag_views import describe_flags
from app.features.investigation.application.read_component import read_entity_component
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import (
    CreateFlagInput,
    IdempotencyInput,
    RiskFlagViewDto,
)
from app.features.risk_registry.api import CreateRiskFlagCommand, RequestIdempotency


async def create_flag(
    runtime: Runtime,
    payload: CreateFlagInput,
    principal: str,
    idempotency: IdempotencyInput,
) -> RiskFlagViewDto:
    component = await read_entity_component(runtime, payload.entity_id)
    command = CreateRiskFlagCommand(
        entity_id=payload.entity_id,
        risk_level=payload.risk_level,
        reason_codes=payload.reason_codes,
        expires_at=payload.expires_at,
        component_version=payload.component_version,
        current_component_version=component.component_version,
        requested_by=principal,
    )
    flag = await runtime.registry.create_flag(
        command,
        RequestIdempotency(key=idempotency.key, principal=principal, method=idempotency.method, path=idempotency.path),
    )
    return (await describe_flags(runtime, [flag]))[0]
