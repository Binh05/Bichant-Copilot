from typing import Any

from app.features.casework.application.commands import TransactionChanges
from app.features.casework.web.schemas.cases import CaseDetailSchema
from app.features.casework.web.schemas.common import RequestSchema, ResponseSchema
from app.features.casework.web.schemas.review import TransactionSchema


class TotalsSchema(ResponseSchema):
    total_outgoing_vnd: int
    total_incoming_vnd: int
    loss_vnd: int
    currency: str


class TimelineSchema(ResponseSchema):
    transactions: list[TransactionSchema]
    totals: TotalsSchema


class TransactionPatchRequest(RequestSchema):
    direction: Any = None
    amount_vnd: Any = None
    occurred_at: Any = None
    transaction_code: str | None = None
    bank_name: str | None = None
    counterparty_name: str | None = None
    counterparty_account: dict[str, Any] | None = None
    confirm: bool = False

    def to_changes(self) -> TransactionChanges:
        return TransactionChanges(values=self.model_dump(include=self.model_fields_set))


class TransactionCreateRequest(RequestSchema):
    direction: str
    amount_vnd: Any
    occurred_at: str
    transaction_code: str | None = None
    bank_name: str | None = None
    counterparty_name: str | None = None
    counterparty_account: dict[str, Any] | None = None

    def to_changes(self) -> TransactionChanges:
        return TransactionChanges(values=self.model_dump(exclude_unset=True))


class TransactionUpdateSchema(ResponseSchema):
    transaction: TransactionSchema
    totals: TotalsSchema


class ConfirmSchema(ResponseSchema):
    case: CaseDetailSchema
    totals: TotalsSchema
    action_item_count: int
