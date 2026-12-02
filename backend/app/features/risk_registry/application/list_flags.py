from app.features.risk_registry.application.mapping import to_flag_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import RiskFlagCursor, RiskFlagPage
from app.features.risk_registry.domain.appeal_policy import parse_page_size
from app.features.risk_registry.domain.errors import RuleViolation
from app.features.risk_registry.domain.flag_policy import (
    parse_flag_status,
    parse_risk_level,
)


async def list_risk_flags(
    runtime: Runtime,
    status: str | None,
    risk_level: str | None,
    limit: int,
    after: RiskFlagCursor | None,
) -> RiskFlagPage:
    try:
        parsed_status = None if status is None else parse_flag_status(status)
        parsed_level = None if risk_level is None else parse_risk_level(risk_level)
        page_size = parse_page_size(limit)
    except RuleViolation as violation:
        raise app_error(violation) from violation
    cursor = None if after is None else (after.created_at, after.flag_id)
    async with runtime.transaction() as repos:
        rows = await repos.flags.list(parsed_status, parsed_level, page_size + 1, cursor)
    page = rows[:page_size]
    next_cursor = None
    if len(rows) > page_size:
        last = page[-1]
        next_cursor = RiskFlagCursor(created_at=last.created_at, flag_id=last.id)
    return RiskFlagPage(items=tuple(to_flag_dto(flag) for flag in page), next_cursor=next_cursor)
