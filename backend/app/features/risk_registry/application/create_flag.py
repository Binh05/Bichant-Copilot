from app.core.exceptions import AppException, ErrorCode
from app.features.risk_registry.application.access import require_component_version
from app.features.risk_registry.application.idempotent import run_idempotent
from app.features.risk_registry.application.mapping import to_flag_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import (
    CreateRiskFlagCommand,
    RequestIdempotency,
    RiskFlagDto,
)
from app.features.risk_registry.domain.errors import InvalidValue, Reason, RuleViolation
from app.features.risk_registry.domain.flag_policy import (
    is_active,
    new_pending_flag,
    parse_risk_level,
    require_future_expiry,
)
from app.features.risk_registry.domain.reasons import parse_reason_codes

CREATED_STATUS = 201


async def create_risk_flag(
    runtime: Runtime,
    command: CreateRiskFlagCommand,
    idempotency: RequestIdempotency,
) -> RiskFlagDto:
    try:
        level = parse_risk_level(command.risk_level)
        reasons = parse_reason_codes(command.reason_codes)
        component_version = require_component_version(command.component_version)
        current_version = require_component_version(command.current_component_version)
        require_future_expiry(command.expires_at, runtime.now())
    except RuleViolation as violation:
        raise app_error(violation) from violation
    payload = {
        "entity_id": str(command.entity_id),
        "risk_level": level.value,
        "reason_codes": list(reasons),
        "expires_at": None if command.expires_at is None else command.expires_at.isoformat(),
        "component_version": component_version,
    }

    async with runtime.transaction() as repos:

        async def produce() -> RiskFlagDto:
            if component_version != current_version:
                raise AppException(ErrorCode.STALE_COMPONENT)
            now = runtime.now()
            await repos.flags.lock_entity(command.entity_id)
            existing = await repos.flags.active_for_entity(command.entity_id, now)
            if existing is not None and is_active(existing, now):
                raise AppException(ErrorCode.ACTIVE_RISK_FLAG_EXISTS)
            support = await runtime.support.entity_support(command.entity_id)
            if support is None:
                raise app_error(InvalidValue(Reason.NO_SUPPORTING_CASES))
            try:
                flag = new_pending_flag(
                    flag_id=runtime.new_id(),
                    entity_id=command.entity_id,
                    risk_level=level,
                    reason_codes=reasons,
                    supporting_case_count=support.supporting_case_count,
                    recipient_case_count=support.recipient_case_count,
                    expires_at=command.expires_at,
                    now=now,
                )
            except RuleViolation as violation:
                raise app_error(violation) from violation
            await repos.flags.add(flag)
            return to_flag_dto(flag)

        return await run_idempotent(repos, idempotency, payload, RiskFlagDto, CREATED_STATUS, produce)
