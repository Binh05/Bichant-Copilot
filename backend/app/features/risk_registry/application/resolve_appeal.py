from app.features.risk_registry.application.access import (
    open_appeal_for_update,
    require_if_match,
)
from app.features.risk_registry.application.mapping import to_appeal_dto, to_flag_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import (
    AppealDecisionCommand,
    AppealResolutionDto,
)
from app.features.risk_registry.domain import appeal_policy, flag_policy
from app.features.risk_registry.domain.errors import RuleViolation
from app.features.risk_registry.domain.records import FlagStatus
from app.features.risk_registry.domain.review_text import (
    normalize_note,
    normalize_reviewer,
)


async def resolve_appeal(runtime: Runtime, command: AppealDecisionCommand) -> AppealResolutionDto:
    if_match = require_if_match(command.if_match)
    try:
        reviewer = normalize_reviewer(command.reviewer)
        note = str(normalize_note(command.resolution_note, required=True))
    except RuleViolation as violation:
        raise app_error(violation) from violation
    async with runtime.transaction() as repos:
        appeal = await open_appeal_for_update(repos, command.appeal_id, if_match)
        now = runtime.now()
        try:
            resolved = appeal_policy.resolve(appeal, note=note, now=now)
        except RuleViolation as violation:
            raise app_error(violation) from violation
        saved_appeal = await repos.appeals.save(resolved)
        flag = await repos.flags.get(appeal.risk_flag_id, lock=True)
        if flag is not None and flag.status is FlagStatus.APPROVED:
            flag = await repos.flags.save(flag_policy.revoke(flag, reviewer=reviewer, reason=note, now=now))
        return AppealResolutionDto(
            appeal=to_appeal_dto(saved_appeal),
            flag=None if flag is None else to_flag_dto(flag),
        )
