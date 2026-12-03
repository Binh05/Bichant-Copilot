from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.risk_registry.domain.errors import (
    InvalidTransition,
    Reason,
    RuleViolation,
)

FIELD_BY_REASON = {
    Reason.ACCOUNT_NUMBER_INVALID: "account_number",
    Reason.BANK_CODE_INVALID: "bank_code",
    Reason.REASON_CODES_INVALID: "reason_codes",
    Reason.REASON_CODE_UNSUPPORTED: "reason_codes",
    Reason.RISK_LEVEL_INVALID: "risk_level",
    Reason.STATUS_INVALID: "status",
    Reason.LIMIT_INVALID: "limit",
    Reason.EXPIRY_NOT_IN_FUTURE: "expires_at",
    Reason.NO_SUPPORTING_CASES: "entity_id",
    Reason.NOTE_INVALID: "note",
    Reason.REVIEWER_INVALID: "reviewer",
    Reason.EMAIL_INVALID: "contact_email",
    Reason.STATEMENT_INVALID: "statement",
    Reason.COMPONENT_VERSION_INVALID: "component_version",
}


def app_error(violation: RuleViolation) -> AppException:
    if isinstance(violation, InvalidTransition):
        code, message = ErrorCode.INVALID_CASE_STATE, "Trạng thái không cho phép thao tác."
    else:
        code, message = ErrorCode.VALIDATION_ERROR, "Giá trị không hợp lệ."
    return AppException(
        code,
        details=[
            ErrorDetail(
                field=FIELD_BY_REASON.get(violation.reason),
                code=violation.reason.value,
                message=message,
            )
        ],
    )
