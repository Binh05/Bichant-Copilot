from app.features.risk_registry.application.access import (
    open_flag_for_update,
    require_if_match,
)
from app.features.risk_registry.application.mapping import to_flag_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import FlagDecisionCommand, RiskFlagDto
from app.features.risk_registry.domain import flag_policy
from app.features.risk_registry.domain.errors import RuleViolation
from app.features.risk_registry.domain.review_text import (
    normalize_note,
    normalize_reviewer,
)


async def reject_risk_flag(runtime: Runtime, command: FlagDecisionCommand) -> RiskFlagDto:
    if_match = require_if_match(command.if_match)
    try:
        reviewer = normalize_reviewer(command.reviewer)
        reason = normalize_note(command.note, required=True)
    except RuleViolation as violation:
        raise app_error(violation) from violation
    async with runtime.transaction() as repos:
        flag = await open_flag_for_update(repos, command.flag_id, if_match)
        try:
            rejected = flag_policy.reject(flag, reviewer=reviewer, reason=str(reason), now=runtime.now())
        except RuleViolation as violation:
            raise app_error(violation) from violation
        return to_flag_dto(await repos.flags.save(rejected))
