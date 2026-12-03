from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail

IF_MATCH_HEADER = "If-Match"


def invalid_field(field: str) -> AppException:
    return AppException(
        ErrorCode.VALIDATION_ERROR,
        details=[
            ErrorDetail(
                field=field,
                code=ErrorCode.VALIDATION_ERROR.value,
                message="Giá trị không hợp lệ.",
            )
        ],
    )


def invalid_cursor() -> AppException:
    return AppException(
        ErrorCode.INVALID_REQUEST,
        details=[
            ErrorDetail(
                field="cursor",
                code=ErrorCode.INVALID_REQUEST.value,
                message="Cursor không hợp lệ hoặc đã hết hạn.",
            )
        ],
    )


def require_if_match(value: str | None) -> str:
    if value is None or not value.strip():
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
    return value
