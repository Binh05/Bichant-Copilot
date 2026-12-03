from app.features.risk_registry.application.mapping import to_appeal_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import AppealCursor, AppealPage
from app.features.risk_registry.domain.appeal_policy import (
    parse_appeal_status,
    parse_page_size,
)
from app.features.risk_registry.domain.errors import RuleViolation


async def list_appeals(
    runtime: Runtime,
    status: str | None,
    limit: int,
    after: AppealCursor | None,
) -> AppealPage:
    try:
        parsed_status = None if status is None else parse_appeal_status(status)
        page_size = parse_page_size(limit)
    except RuleViolation as violation:
        raise app_error(violation) from violation
    cursor = None if after is None else (after.created_at, after.appeal_id)
    async with runtime.transaction() as repos:
        rows = await repos.appeals.list(parsed_status, page_size + 1, cursor)
    page = rows[:page_size]
    next_cursor = None
    if len(rows) > page_size:
        last = page[-1]
        next_cursor = AppealCursor(created_at=last.created_at, appeal_id=last.id)
    return AppealPage(items=tuple(to_appeal_dto(appeal) for appeal in page), next_cursor=next_cursor)
