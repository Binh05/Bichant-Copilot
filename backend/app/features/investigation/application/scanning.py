from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.api import ConfirmedCaseCursor, ConfirmedCaseDto
from app.features.investigation.application.runtime import Runtime
from app.features.risk_registry.api import RiskFlagCursor

SCAN_PAGE_SIZE = 100
MAX_SCAN_PAGES = 100
PENDING_STATUS = "pending"


async def scan_confirmed_cases(runtime: Runtime) -> list[ConfirmedCaseDto]:
    cases: list[ConfirmedCaseDto] = []
    after: ConfirmedCaseCursor | None = None
    for _ in range(MAX_SCAN_PAGES):
        page = await runtime.casework.confirmed_page(SCAN_PAGE_SIZE, after)
        cases.extend(page.items)
        if page.next_cursor is None:
            return cases
        after = page.next_cursor
    raise AppException(ErrorCode.SERVICE_UNAVAILABLE)


async def scan_pending_flag_entities(runtime: Runtime) -> frozenset[UUID]:
    entity_ids: set[UUID] = set()
    after: RiskFlagCursor | None = None
    for _ in range(MAX_SCAN_PAGES):
        page = await runtime.registry.list_flags(PENDING_STATUS, None, SCAN_PAGE_SIZE, after)
        entity_ids.update(item.entity_id for item in page.items)
        if page.next_cursor is None:
            return frozenset(entity_ids)
        after = page.next_cursor
    raise AppException(ErrorCode.SERVICE_UNAVAILABLE)
