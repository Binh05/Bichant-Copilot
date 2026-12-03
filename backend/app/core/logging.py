import logging
import re
from typing import Any

from app.core.request_id import current_request_id

_REDACTED = "[redacted]"
_FILE_TOKEN_PATTERN = re.compile(r"(?<=/files/)[^\s/?#'\"]+")
_CASE_TOKEN_PATTERN = re.compile(r"\bgv_(?:case|appeal_ref)_[A-Za-z0-9._-]+")
_PATH_PATTERNS: tuple[re.Pattern[str], ...] = (_FILE_TOKEN_PATTERN, _CASE_TOKEN_PATTERN)
_PATTERNS: tuple[re.Pattern[str], ...] = (
    _FILE_TOKEN_PATTERN,
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"),
    _CASE_TOKEN_PATTERN,
    re.compile(r"(?i)\bhttps?://[^\s'\"<>]+"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?i)\b(password|secret|token|api[_-]?key)\b\s*[=:]\s*\S+"),
    re.compile(r"\+?\d[\d\s.-]{7,}\d"),
)
_ACCESS_LOG_ARGUMENT_COUNT = 5
_PASSTHROUGH_KEYS = frozenset({"request_id"})
_STANDARD_RECORD_KEYS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


def redact(value: str) -> str:
    for pattern in _PATTERNS:
        value = pattern.sub(_REDACTED, value)
    return value


def redact_path(value: str) -> str:
    for pattern in _PATH_PATTERNS:
        value = pattern.sub(_REDACTED, value)
    return value


def _redact_extra(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _REDACTED


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:
            exception = record.exc_info[1]
            record.exception_type = type(exception).__name__ if exception else None
            record.exc_info = None
            record.exc_text = None
        record.stack_info = None
        for key in set(vars(record)) - _STANDARD_RECORD_KEYS - _PASSTHROUGH_KEYS:
            setattr(record, key, _redact_extra(getattr(record, key)))
        if getattr(record, "request_id", None) is None:
            record.request_id = current_request_id.get()
        return True


class AccessLogRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        arguments = record.args
        if not isinstance(arguments, tuple) or len(arguments) != _ACCESS_LOG_ARGUMENT_COUNT:
            return False
        client, method, path, http_version, status_code = arguments
        record.args = (client, method, redact_path(str(path)), http_version, status_code)
        return True


def _attach_filter(logger: logging.Logger, filter_type: type[logging.Filter]) -> None:
    if not any(isinstance(existing, filter_type) for existing in logger.filters):
        logger.addFilter(filter_type())


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s request_id=%(request_id)s %(message)s")
        )
        root.addHandler(handler)
    for handler in root.handlers:
        if not any(isinstance(existing, RedactionFilter) for existing in handler.filters):
            handler.addFilter(RedactionFilter())
    _attach_filter(logging.getLogger("uvicorn.access"), AccessLogRedactionFilter)
    _attach_filter(logging.getLogger("uvicorn.error"), RedactionFilter)
