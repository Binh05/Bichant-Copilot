import asyncio

from pydantic import BaseModel, ValidationError

from app.core.config import McpScope, get_settings
from app.core.exceptions import AppException, ErrorCode
from app.core.rate_limit import get_rate_limiter, partner_policy
from app.core.security import Principal, get_credential_registry
from app.features.risk_registry.api import AccountRiskCheckDto, check_recipient_account
from app.features.safety.api import (
    ScamCheckRequest,
    ScamCheckResult,
    check_scam_message,
)

MCP_CHECK_BUCKET = "mcp:check"
MAX_ACCOUNT_NUMBER_LENGTH = 64
MAX_BANK_CODE_LENGTH = 40


class RecipientCheckResult(BaseModel):
    match: bool
    risk_level: str
    decision: str
    reason_codes: list[str]
    message: str
    checked_at: str
    disclaimer: str


def authorize_client() -> Principal:
    presented = get_settings().mcp_client_key
    if presented is None:
        raise AppException(ErrorCode.AUTHENTICATION_REQUIRED)
    principal = get_credential_registry().authenticate_mcp(presented.get_secret_value())
    if principal is None:
        raise AppException(ErrorCode.INVALID_CREDENTIAL)
    if McpScope.CHECK.value not in principal.scopes:
        raise AppException(ErrorCode.INSUFFICIENT_SCOPE)
    get_rate_limiter().consume(MCP_CHECK_BUCKET, principal.key_id, partner_policy())
    return principal


def to_recipient_result(dto: AccountRiskCheckDto) -> RecipientCheckResult:
    return RecipientCheckResult(
        match=dto.match,
        risk_level=dto.risk_level,
        decision=dto.decision,
        reason_codes=list(dto.reason_codes),
        message=dto.message,
        checked_at=dto.checked_at.isoformat(),
        disclaimer=dto.disclaimer,
    )


def validate_account_input(account_number: str, bank_code: str) -> None:
    if (
        not 0 < len(account_number) <= MAX_ACCOUNT_NUMBER_LENGTH
        or not 0 < len(bank_code) <= MAX_BANK_CODE_LENGTH
    ):
        raise AppException(ErrorCode.VALIDATION_ERROR)


async def run_recipient_check(account_number: str, bank_code: str) -> RecipientCheckResult:
    authorize_client()
    validate_account_input(account_number, bank_code)
    try:
        dto = await asyncio.wait_for(
            check_recipient_account(account_number, bank_code),
            timeout=get_settings().mcp_tool_timeout_seconds,
        )
    except TimeoutError as exc:
        raise AppException(ErrorCode.SERVICE_UNAVAILABLE) from exc
    return to_recipient_result(dto)


async def run_message_check(content: str) -> ScamCheckResult:
    authorize_client()
    try:
        request = ScamCheckRequest(content=content)
    except ValidationError as exc:
        raise AppException(ErrorCode.VALIDATION_ERROR) from exc
    try:
        return await asyncio.wait_for(
            check_scam_message(request),
            timeout=get_settings().mcp_message_check_timeout_seconds,
        )
    except TimeoutError as exc:
        raise AppException(ErrorCode.SERVICE_UNAVAILABLE) from exc
