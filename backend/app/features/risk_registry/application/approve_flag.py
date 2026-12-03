from app.features.risk_registry.application.access import (
    open_flag_for_update,
    require_if_match,
)
from app.features.risk_registry.application.mapping import to_flag_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import FlagDecisionCommand, RiskFlagDto
from app.features.risk_registry.domain import flag_policy
from app.features.risk_registry.domain.errors import InvalidValue, Reason, RuleViolation
from app.features.risk_registry.domain.review_text import (
    normalize_note,
    normalize_reviewer,
)


async def approve_risk_flag(runtime: Runtime, command: FlagDecisionCommand) -> RiskFlagDto:
    if_match = require_if_match(command.if_match)
    try:
        reviewer = normalize_reviewer(command.reviewer)
        note = normalize_note(command.note, required=False)
    except RuleViolation as violation:
        raise app_error(violation) from violation
    async with runtime.transaction() as repos:
        flag = await open_flag_for_update(repos, command.flag_id, if_match)
        try:
            flag_policy.require_pending(flag)
            support = await runtime.support.entity_support(flag.entity_id)
            if support is None:
                raise InvalidValue(Reason.NO_SUPPORTING_CASES)
            approved = flag_policy.approve(
                flag,
                supporting_case_count=support.supporting_case_count,
                recipient_case_count=support.recipient_case_count,
                reviewer=reviewer,
                note=note,
                now=runtime.now(),
            )
        except RuleViolation as violation:
            raise app_error(violation) from violation
        return to_flag_dto(await repos.flags.save(approved))
