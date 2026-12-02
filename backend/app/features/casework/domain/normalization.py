import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from app.features.casework.domain.errors import InvalidValue

MASK = "••••"
MAX_VISIBLE_DIGITS = 4
_ACCOUNT_PATTERN = re.compile(r"[A-Z0-9]{4,32}")
_BANK_CODE_PATTERN = re.compile(r"[A-Z0-9][A-Z0-9_.-]{1,19}")
_ACCOUNT_SEPARATORS = re.compile(r"[\s-]")
_PHONE_SEPARATORS = re.compile(r"[\s().-]")
_INTERNATIONAL_PHONE = re.compile(r"\+\d{8,15}")
_LOCAL_PHONE = re.compile(r"0\d{9}")
_COUNTRY_PREFIXED_PHONE = re.compile(r"84\d{9}")
_VIETNAM_E164 = re.compile(r"\+84\d{9}")
_MAX_URL_LENGTH = 2048
_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True, slots=True)
class BankAccountIdentity:
    account_number: str
    bank_code: str

    @property
    def normalized(self) -> str:
        return f"{self.bank_code}:{self.account_number}"

    @property
    def masked(self) -> str:
        visible = min(MAX_VISIBLE_DIGITS, len(self.account_number) // 2)
        return f"{self.bank_code} {MASK} {self.account_number[-visible:]}"


def _text(value: object, reason: str) -> str:
    if not isinstance(value, str):
        raise InvalidValue(reason)
    return unicodedata.normalize("NFKC", value).strip()


def normalize_bank_code(value: object) -> str:
    code = _text(value, "BANK_CODE_INVALID").upper()
    if not _BANK_CODE_PATTERN.fullmatch(code):
        raise InvalidValue("BANK_CODE_INVALID")
    return code


def normalize_account_number(value: object) -> str:
    number = _ACCOUNT_SEPARATORS.sub("", _text(value, "ACCOUNT_NUMBER_INVALID")).upper()
    if not _ACCOUNT_PATTERN.fullmatch(number):
        raise InvalidValue("ACCOUNT_NUMBER_INVALID")
    return number


def bank_account_identity(account_number: object, bank_code: object) -> BankAccountIdentity:
    return BankAccountIdentity(
        account_number=normalize_account_number(account_number),
        bank_code=normalize_bank_code(bank_code),
    )


def normalize_phone(value: object) -> str:
    compact = _PHONE_SEPARATORS.sub("", _text(value, "PHONE_INVALID"))
    if _INTERNATIONAL_PHONE.fullmatch(compact):
        candidate = compact
    elif _LOCAL_PHONE.fullmatch(compact):
        candidate = "+84" + compact[1:]
    elif _COUNTRY_PREFIXED_PHONE.fullmatch(compact):
        candidate = "+" + compact
    else:
        raise InvalidValue("PHONE_INVALID")
    if candidate.startswith("+84") and not _VIETNAM_E164.fullmatch(candidate):
        raise InvalidValue("PHONE_INVALID")
    return candidate


def mask_phone(normalized: str) -> str:
    if _VIETNAM_E164.fullmatch(normalized):
        local = "0" + normalized[3:]
        return f"{local[:2]}{MASK}{local[-4:]}"
    return f"{normalized[:3]}{MASK}{normalized[-4:]}"


def normalize_url(value: object) -> str:
    text = _text(value, "URL_INVALID")
    if not text or len(text) > _MAX_URL_LENGTH:
        raise InvalidValue("URL_INVALID")
    if any(character.isspace() or unicodedata.category(character) == "Cc" for character in text):
        raise InvalidValue("URL_INVALID")
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise InvalidValue("URL_INVALID") from exc
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not host or parts.username or parts.password:
        raise InvalidValue("URL_INVALID")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, parts.path, parts.query, ""))


def mask_url(normalized: str) -> str:
    return urlsplit(normalized).hostname or MASK
