import re
import unicodedata
from dataclasses import dataclass

from app.features.risk_registry.domain.errors import InvalidValue, Reason

_ACCOUNT_PATTERN = re.compile(r"[A-Z0-9]{4,32}")
_BANK_CODE_PATTERN = re.compile(r"[A-Z0-9][A-Z0-9_.-]{1,19}")
_ACCOUNT_SEPARATORS = re.compile(r"[\s-]")


@dataclass(frozen=True, slots=True)
class AccountIdentity:
    account_number: str
    bank_code: str

    @property
    def normalized(self) -> str:
        return f"{self.bank_code}:{self.account_number}"


def _text(value: object, reason: Reason) -> str:
    if not isinstance(value, str):
        raise InvalidValue(reason)
    return unicodedata.normalize("NFKC", value).strip()


def normalize_bank_code(value: object) -> str:
    code = _text(value, Reason.BANK_CODE_INVALID).upper()
    if not _BANK_CODE_PATTERN.fullmatch(code):
        raise InvalidValue(Reason.BANK_CODE_INVALID)
    return code


def normalize_account_number(value: object) -> str:
    number = _ACCOUNT_SEPARATORS.sub("", _text(value, Reason.ACCOUNT_NUMBER_INVALID)).upper()
    if not _ACCOUNT_PATTERN.fullmatch(number):
        raise InvalidValue(Reason.ACCOUNT_NUMBER_INVALID)
    return number


def account_identity(account_number: object, bank_code: object) -> AccountIdentity:
    return AccountIdentity(
        account_number=normalize_account_number(account_number),
        bank_code=normalize_bank_code(bank_code),
    )
