from app.features.investigation.application.cursors import (
    APPEAL_PURPOSE,
    decode_time_cursor,
    encode_time_cursor,
)
from app.features.investigation.application.errors import invalid_field
from app.features.investigation.application.mapping import to_appeal_view
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import AppealPageDto
from app.features.risk_registry.api import AppealCursor


async def list_appeals(
    runtime: Runtime,
    status: str | None,
    cursor: str | None,
    limit: int,
) -> AppealPageDto:
    if isinstance(limit, bool) or not 1 <= limit <= 100:
        raise invalid_field("limit")
    fingerprint = f"{status}"
    position = decode_time_cursor(APPEAL_PURPOSE, fingerprint, cursor)
    after = None if position is None else AppealCursor(created_at=position[0], appeal_id=position[1])
    page = await runtime.registry.list_appeals(status, limit, after)
    next_cursor = (
        None
        if page.next_cursor is None
        else encode_time_cursor(APPEAL_PURPOSE, fingerprint, page.next_cursor.created_at, page.next_cursor.appeal_id)
    )
    return AppealPageDto(items=tuple(to_appeal_view(item) for item in page.items), next_cursor=next_cursor)
