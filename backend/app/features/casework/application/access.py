from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.core.security import verify_case_token
from app.features.casework.application.ports import Repositories
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.etag import etag_matches
from app.features.casework.domain.records import Case, StoredCase
from app.features.casework.domain.states import CaseStatus

IF_MATCH_HEADER = "If-Match"


def _authorized(stored: StoredCase | None, token: str, now: datetime) -> StoredCase:
    if (
        stored is None
        or stored.case.expires_at <= now
        or not verify_case_token(token, stored.token_hash)
    ):
        raise AppException(ErrorCode.CASE_NOT_FOUND)
    return stored


async def open_case(
    repos: Repositories,
    case_id: UUID,
    token: str,
    now: datetime,
    *,
    lock: bool = True,
) -> Case:
    stored = _authorized(await repos.cases.load(case_id, lock=False), token, now)
    if lock:
        stored = _authorized(await repos.cases.load(case_id, lock=True), token, now)
    return stored.case


def require_state(case: Case, allowed: Collection[CaseStatus]) -> None:
    if case.status not in allowed:
        raise AppException(ErrorCode.INVALID_CASE_STATE)


def invalid_value(field: str, error: InvalidValue) -> AppException:
    return AppException(
        ErrorCode.FIELD_VALUE_INVALID,
        details=[
            ErrorDetail(field=field, code=error.reason, message="Giá trị không hợp lệ."),
        ],
    )


def require_current_version(if_match: str | None, version: int) -> None:
    if if_match is None:
        raise AppException(
            ErrorCode.INVALID_REQUEST,
            details=[
                ErrorDetail(
                    field=IF_MATCH_HEADER,
                    code=ErrorCode.INVALID_REQUEST.value,
                    message="Thiếu If-Match.",
                )
            ],
        )
    if not etag_matches(if_match, version):
        raise AppException(ErrorCode.STALE_RESOURCE)
