import re
import unicodedata
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.normalization import (
    bank_account_identity,
    normalize_phone,
    normalize_url,
)
from app.features.casework.domain.states import MAX_AMOUNT_VND, Direction

_KEPT_CONTROLS = {"\n"}
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ID_NUMBER = re.compile(r"\d{9}|\d{12}")
_ID_SEPARATORS = re.compile(r"[\s.-]")
MIN_DATE = date(1900, 1, 1)


def clean_text(value: object, *, multiline: bool = False) -> str:
    if not isinstance(value, str):
        raise InvalidValue("TEXT_INVALID")
    kept = "".join(
        character
        for character in unicodedata.normalize("NFC", value)
        if (multiline and character in _KEPT_CONTROLS)
        or unicodedata.category(character) not in {"Cc", "Cf", "Cs", "Co", "Cn"}
    )
    return kept.strip()


def bounded_text(value: object, max_length: int, *, multiline: bool = False) -> str:
    text = clean_text(value, multiline=multiline)
    if not text or len(text) > max_length:
        raise InvalidValue("TEXT_LENGTH_INVALID")
    return text


def optional_text(value: object, max_length: int) -> str | None:
    if value is None:
        return None
    return bounded_text(value, max_length)


def normalize_instant(value: object) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise InvalidValue("DATETIME_INVALID") from exc
    else:
        raise InvalidValue("DATETIME_INVALID")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidValue("DATETIME_TIMEZONE_REQUIRED")
    return parsed.astimezone(UTC)


def normalize_date(value: object) -> str:
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value.strip()):
        raise InvalidValue("DATE_INVALID")
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError as exc:
        raise InvalidValue("DATE_INVALID") from exc
    if parsed < MIN_DATE:
        raise InvalidValue("DATE_INVALID")
    return parsed.isoformat()


def normalize_id_number(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidValue("ID_NUMBER_INVALID")
    number = _ID_SEPARATORS.sub("", unicodedata.normalize("NFKC", value))
    if not _ID_NUMBER.fullmatch(number):
        raise InvalidValue("ID_NUMBER_INVALID")
    return number


def format_instant(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def amount_vnd(value: object) -> int:
    if type(value) is not int or value <= 0 or value > MAX_AMOUNT_VND:
        raise InvalidValue("AMOUNT_INVALID")
    return value


def direction(value: object) -> Direction:
    try:
        return Direction(value)
    except ValueError as exc:
        raise InvalidValue("DIRECTION_INVALID") from exc


def _account(value: object) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != {"account_number", "bank_code"}:
        raise InvalidValue("ACCOUNT_INVALID")
    identity = bank_account_identity(value["account_number"], value["bank_code"])
    return {"account_number": identity.account_number, "bank_code": identity.bank_code}


def _text_rule(max_length: int, *, multiline: bool = False) -> Callable[[object], Any]:
    return lambda value: bounded_text(value, max_length, multiline=multiline)


_VALIDATORS: dict[str, Callable[[object], Any]] = {
    "victim.full_name": _text_rule(200),
    "victim.phone": normalize_phone,
    "victim.address": _text_rule(500, multiline=True),
    "victim.date_of_birth": normalize_date,
    "victim.id_number": normalize_id_number,
    "victim.id_issued_on": normalize_date,
    "victim.id_issued_by": _text_rule(150),
    "incident.summary": _text_rule(5000, multiline=True),
    "incident.started_at": lambda value: format_instant(normalize_instant(value)),
    "transaction.amount_vnd": amount_vnd,
    "transaction.direction": lambda value: direction(value).value,
    "transaction.occurred_at": lambda value: format_instant(normalize_instant(value)),
    "transaction.code": _text_rule(100),
    "recipient.account_number": _account,
    "recipient.name": _text_rule(200),
    "contact.phone": normalize_phone,
    "contact.url": normalize_url,
}

KNOWN_FIELD_KEYS = frozenset(_VALIDATORS)


def validate_confirmed_value(field_key: str, value: object) -> Any:
    validator = _VALIDATORS.get(field_key)
    if validator is None:
        raise InvalidValue("FIELD_KEY_UNKNOWN")
    return validator(value)
