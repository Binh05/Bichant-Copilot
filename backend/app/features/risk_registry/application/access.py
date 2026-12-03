from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.risk_registry.application.ports import Repositories
from app.features.risk_registry.domain.errors import InvalidValue, Reason
from app.features.risk_registry.domain.etag import etag_matches
from app.features.risk_registry.domain.records import Appeal, RiskFlag

IF_MATCH_HEADER = "If-Match"
COMPONENT_VERSION_PREFIX = "sha256:"
COMPONENT_VERSION_HEX_LENGTH = 64


def require_if_match(if_match: str | None) -> str:
    if if_match is None or not if_match.strip():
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
    return if_match


def require_current_version(if_match: str, version: int) -> None:
    if not etag_matches(if_match, version):
        raise AppException(ErrorCode.STALE_RESOURCE)


async def open_flag_for_update(repos: Repositories, flag_id: UUID, if_match: str) -> RiskFlag:
    flag = await repos.flags.get(flag_id, lock=True)
    if flag is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    require_current_version(if_match, flag.version)
    return flag


async def open_appeal_for_update(repos: Repositories, appeal_id: UUID, if_match: str) -> Appeal:
    appeal = await repos.appeals.get(appeal_id, lock=True)
    if appeal is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    require_current_version(if_match, appeal.version)
    return appeal


def require_component_version(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidValue(Reason.COMPONENT_VERSION_INVALID)
    digest = value.removeprefix(COMPONENT_VERSION_PREFIX)
    if (
        not value.startswith(COMPONENT_VERSION_PREFIX)
        or len(digest) != COMPONENT_VERSION_HEX_LENGTH
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        raise InvalidValue(Reason.COMPONENT_VERSION_INVALID)
    return value
