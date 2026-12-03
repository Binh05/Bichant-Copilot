from app.features.investigation.application.cursors import (
    FLAG_PURPOSE,
    decode_time_cursor,
    encode_time_cursor,
)
from app.features.investigation.application.errors import invalid_field
from app.features.investigation.application.flag_views import describe_flags
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import RiskFlagPageDto
from app.features.risk_registry.api import RiskFlagCursor


async def list_flags(
    runtime: Runtime,
    status: str | None,
    risk_level: str | None,
    cursor: str | None,
    limit: int,
) -> RiskFlagPageDto:
    if isinstance(limit, bool) or not 1 <= limit <= 100:
        raise invalid_field("limit")
    fingerprint = f"{status}|{risk_level}"
    position = decode_time_cursor(FLAG_PURPOSE, fingerprint, cursor)
    after = None if position is None else RiskFlagCursor(created_at=position[0], flag_id=position[1])
    page = await runtime.registry.list_flags(status, risk_level, limit, after)
    next_cursor = (
        None
        if page.next_cursor is None
        else encode_time_cursor(FLAG_PURPOSE, fingerprint, page.next_cursor.created_at, page.next_cursor.flag_id)
    )
    return RiskFlagPageDto(items=await describe_flags(runtime, page.items), next_cursor=next_cursor)
