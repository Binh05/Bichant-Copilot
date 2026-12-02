import logging
import re
from typing import Any

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import (
    ERROR_DEFINITIONS,
    AppException,
    ErrorCode,
    filter_error_headers,
)
from app.core.request_id import REQUEST_ID_HEADER, create_request_id
from app.core.responses import ErrorDetail, error_response


logger = logging.getLogger("app.errors")


_HTTP_ERROR_CODES = {
    400: ErrorCode.INVALID_REQUEST,
    401: ErrorCode.AUTHENTICATION_REQUIRED,
    403: ErrorCode.INSUFFICIENT_SCOPE,
    404: ErrorCode.RESOURCE_NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    413: ErrorCode.REQUEST_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    422: ErrorCode.VALIDATION_ERROR,
    429: ErrorCode.RATE_LIMITED,
    503: ErrorCode.SERVICE_UNAVAILABLE,
}


_VALIDATION_MESSAGES = {
    "bool_parsing": "Giá trị phải là boolean.",
    "date_from_datetime_parsing": "Ngày không hợp lệ.",
    "datetime_from_date_parsing": "Thời gian không hợp lệ.",
    "decimal_parsing": "Giá trị phải là số.",
    "enum": "Giá trị không nằm trong danh sách cho phép.",
    "extra_forbidden": "Yêu cầu chứa trường không được hỗ trợ.",
    "float_parsing": "Giá trị phải là số.",
    "int_parsing": "Giá trị phải là số nguyên.",
    "json_invalid": "JSON không hợp lệ.",
    "less_than": "Giá trị vượt quá giới hạn cho phép.",
    "less_than_equal": "Giá trị vượt quá giới hạn cho phép.",
    "list_type": "Giá trị phải là danh sách.",
    "literal_error": "Giá trị không nằm trong danh sách cho phép.",
    "missing": "Trường này là bắt buộc.",
    "string_pattern_mismatch": "Giá trị không đúng định dạng.",
    "string_too_long": "Giá trị quá dài.",
    "string_too_short": "Giá trị quá ngắn.",
    "string_type": "Giá trị phải là chuỗi.",
    "time_parsing": "Thời gian không hợp lệ.",
    "too_long": "Danh sách có quá nhiều phần tử.",
    "too_short": "Danh sách chưa đủ phần tử.",
    "url_parsing": "URL không hợp lệ.",
    "uuid_parsing": "UUID không hợp lệ.",
    "value_error": "Giá trị không hợp lệ.",
}


_FIELD_SEGMENT_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class HandledExceptionShield:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        response_started = False

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception:
            if not response_started:
                raise


def _ensure_request_id(request: Request) -> None:
    if not getattr(request.state, "request_id", None):
        request.state.request_id = create_request_id()


def _json_error(
    request: Request,
    status_code: int,
    code: ErrorCode,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    _ensure_request_id(request)
    response_headers = filter_error_headers(headers)
    response_headers[REQUEST_ID_HEADER] = request.state.request_id
    body = error_response(request, code.value, message, details)
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(mode="json"),
        headers=response_headers,
    )


def _safe_validation_field(error: dict[str, Any]) -> str:
    if error["type"] == "extra_forbidden":
        return "request"
    location = list(error["loc"])
    if location and location[0] in {"body", "path", "query", "header", "cookie"}:
        location = location[1:]
    parts: list[str] = []
    for part in location[:8]:
        if isinstance(part, int):
            parts.append(str(part))
        elif isinstance(part, str) and _FIELD_SEGMENT_PATTERN.fullmatch(part):
            parts.append(part)
        else:
            return "request"
    return ".".join(parts) or "request"


def _safe_validation_message(error_type: str) -> str:
    return _VALIDATION_MESSAGES.get(error_type, "Giá trị không hợp lệ.")


async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    return _json_error(
        request=request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        headers=exc.headers,
    )


async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    details = [
        ErrorDetail(
            field=_safe_validation_field(error),
            code=ErrorCode.VALIDATION_ERROR.value,
            message=_safe_validation_message(error["type"]),
        )
        for error in exc.errors()
    ]
    status_code, message = ERROR_DEFINITIONS[ErrorCode.VALIDATION_ERROR]
    return _json_error(
        request=request,
        status_code=status_code,
        code=ErrorCode.VALIDATION_ERROR,
        message=message,
        details=details,
    )


async def http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    if exc.status_code >= 500:
        code = ErrorCode.INTERNAL_SERVER_ERROR
    else:
        code = _HTTP_ERROR_CODES.get(exc.status_code, ErrorCode.INVALID_REQUEST)
    status_code, message = ERROR_DEFINITIONS[code]
    return _json_error(
        request=request,
        status_code=status_code,
        code=code,
        message=message,
        headers=exc.headers,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    _ensure_request_id(request)
    logger.error(
        "Unhandled application exception",
        extra={
            "request_id": request.state.request_id,
            "exception_type": type(exc).__name__,
        },
    )
    status_code, message = ERROR_DEFINITIONS[ErrorCode.INTERNAL_SERVER_ERROR]
    return _json_error(
        request=request,
        status_code=status_code,
        code=ErrorCode.INTERNAL_SERVER_ERROR,
        message=message,
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppException, app_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.middleware_stack = HandledExceptionShield(app.build_middleware_stack())
