from app.features.risk_registry.application.access import (
    open_appeal_for_update,
    require_if_match,
)
from app.features.risk_registry.application.mapping import to_appeal_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import AppealDecisionCommand, AppealDto
from app.features.risk_registry.domain import appeal_policy
from app.features.risk_registry.domain.errors import RuleViolation
from app.features.risk_registry.domain.review_text import (
    normalize_note,
    normalize_reviewer,
)


async def reject_appeal(runtime: Runtime, command: AppealDecisionCommand) -> AppealDto:
    if_match = require_if_match(command.if_match)
    try:
        normalize_reviewer(command.reviewer)
        note = str(normalize_note(command.resolution_note, required=True))
    except RuleViolation as violation:
        raise app_error(violation) from violation
    async with runtime.transaction() as repos:
        appeal = await open_appeal_for_update(repos, command.appeal_id, if_match)
        try:
            rejected = appeal_policy.reject(appeal, note=note, now=runtime.now())
        except RuleViolation as violation:
            raise app_error(violation) from violation
        return to_appeal_dto(await repos.appeals.save(rejected))
