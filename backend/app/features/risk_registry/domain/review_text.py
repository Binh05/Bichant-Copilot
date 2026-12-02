import re
import unicodedata

from app.features.risk_registry.domain.errors import InvalidValue, Reason

MAX_NOTE_LENGTH = 1000
MAX_REVIEWER_LENGTH = 128
MIN_STATEMENT_LENGTH = 20
MAX_STATEMENT_LENGTH = 5000
MAX_EMAIL_LENGTH = 254
MAX_EMAIL_LOCAL_LENGTH = 64
_ALLOWED_CONTROLS = {"\n", "\r", "\t"}
_EMAIL_PATTERN = re.compile(
    r"[a-z0-9!#$%&'*+/=?^_`{|}~.-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
)
_REVIEWER_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]*")


def _clean(value: object, reason: Reason) -> str:
    if not isinstance(value, str):
        raise InvalidValue(reason)
    text = unicodedata.normalize("NFC", value).strip()
    if any(unicodedata.category(char) == "Cc" and char not in _ALLOWED_CONTROLS for char in text):
        raise InvalidValue(reason)
    return text


def normalize_note(value: object, *, required: bool) -> str | None:
    if value is None:
        if required:
            raise InvalidValue(Reason.NOTE_INVALID)
        return None
    text = _clean(value, Reason.NOTE_INVALID)
    if not text:
        if required:
            raise InvalidValue(Reason.NOTE_INVALID)
        return None
    if len(text) > MAX_NOTE_LENGTH:
        raise InvalidValue(Reason.NOTE_INVALID)
    return text


def normalize_reviewer(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidValue(Reason.REVIEWER_INVALID)
    text = value.strip()
    if len(text) > MAX_REVIEWER_LENGTH or not _REVIEWER_PATTERN.fullmatch(text):
        raise InvalidValue(Reason.REVIEWER_INVALID)
    return text


def normalize_email(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidValue(Reason.EMAIL_INVALID)
    email = unicodedata.normalize("NFKC", value).strip().lower()
    local, _, _ = email.partition("@")
    if (
        len(email) > MAX_EMAIL_LENGTH
        or len(local) > MAX_EMAIL_LOCAL_LENGTH
        or ".." in email
        or local.startswith(".")
        or local.endswith(".")
        or not _EMAIL_PATTERN.fullmatch(email)
    ):
        raise InvalidValue(Reason.EMAIL_INVALID)
    return email


def normalize_statement(value: object) -> str:
    text = _clean(value, Reason.STATEMENT_INVALID)
    if not MIN_STATEMENT_LENGTH <= len(text) <= MAX_STATEMENT_LENGTH:
        raise InvalidValue(Reason.STATEMENT_INVALID)
    return text
