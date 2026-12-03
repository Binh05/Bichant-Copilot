from collections.abc import Callable
from typing import Any, Final

from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import (
    amount_vnd,
    bounded_text,
    direction,
    format_instant,
    normalize_instant,
    validate_confirmed_value,
)
from app.features.casework.domain.normalization import normalize_bank_code
from app.features.casework.domain.states import QuestionTarget

MAX_CODE_LENGTH: Final = 100
ACCOUNT_FIELD_KEY: Final = "recipient.account_number"


def _yes_no(value: object) -> bool:
    if type(value) is not bool:
        raise InvalidValue("YES_NO_REQUIRED")
    return value


_ANSWER_RULES: Final[dict[QuestionTarget, Callable[[object], Any]]] = {
    QuestionTarget.AMOUNT_VND: amount_vnd,
    QuestionTarget.OCCURRED_AT: lambda value: format_instant(normalize_instant(value)),
    QuestionTarget.TRANSACTION_CODE: lambda value: bounded_text(value, MAX_CODE_LENGTH),
    QuestionTarget.BANK_NAME: normalize_bank_code,
    QuestionTarget.COUNTERPARTY_ACCOUNT: lambda value: validate_confirmed_value(ACCOUNT_FIELD_KEY, value),
    QuestionTarget.DIRECTION: lambda value: direction(value).value,
    QuestionTarget.ROLE: _yes_no,
}


def normalize_answer(target: QuestionTarget, value: object) -> Any:
    return _ANSWER_RULES[target](value)
