from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.investigation.application.mapping import to_case_detail
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import CaseDetailDto


async def read_case(runtime: Runtime, case_id: UUID) -> CaseDetailDto:
    case = await runtime.casework.confirmed_case(case_id)
    if case is None:
        raise AppException(ErrorCode.CASE_NOT_FOUND)
    return to_case_detail(case)
