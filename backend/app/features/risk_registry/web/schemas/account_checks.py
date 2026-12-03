from datetime import datetime
from typing import Annotated, Literal

from pydantic import StringConstraints

from app.features.risk_registry.domain.reasons import PublicReason
from app.features.risk_registry.web.schemas.common import RequestSchema, ResponseSchema

RawAccountNumber = Annotated[str, StringConstraints(min_length=1, max_length=64)]
RawBankCode = Annotated[str, StringConstraints(min_length=1, max_length=40)]


class AccountCheckRequest(RequestSchema):
    account_number: RawAccountNumber
    bank_code: RawBankCode


class AccountCheckSchema(ResponseSchema):
    match: bool
    risk_level: Literal["low", "medium", "high", "unknown"]
    decision: Literal["warn", "no_match"]
    reason_codes: list[PublicReason]
    message: str
    appeal_reference: str | None
    checked_at: datetime
    disclaimer: str
