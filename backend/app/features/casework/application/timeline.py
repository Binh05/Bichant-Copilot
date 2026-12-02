from dataclasses import replace
from typing import Any
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import (
    invalid_value,
    open_case,
    require_current_version,
    require_state,
)
from app.features.casework.application.commands import TransactionChanges
from app.features.casework.application.mapping import totals_view, transaction_views
from app.features.casework.application.review_state import move_case
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import (
    TimelineView,
    TransactionUpdateResult,
)
from app.features.casework.domain.case_policy import EDIT_STATES, status_after_edit
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import (
    amount_vnd,
    direction,
    normalize_instant,
    optional_text,
    validate_confirmed_value,
)
from app.features.casework.domain.normalization import bank_account_identity
from app.features.casework.domain.records import Transaction
from app.features.casework.domain.states import EntityType
from app.features.casework.domain.timeline import calculate_totals

ALLOWED_CHANGES = frozenset(
    {
        "direction",
        "amount_vnd",
        "occurred_at",
        "transaction_code",
        "bank_name",
        "counterparty_name",
        "counterparty_account",
        "confirm",
    }
)
MAX_CODE_LENGTH = 100
MAX_NAME_LENGTH = 200


async def read_timeline(runtime: Runtime, case_id: UUID, token: str) -> TimelineView:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        transactions = await repos.transactions.list(case.id)
        return TimelineView(
            transactions=await transaction_views(repos, transactions),
            totals=totals_view(calculate_totals(transactions)),
        )


def _apply_scalar_changes(transaction: Transaction, values: dict[str, Any]) -> Transaction:
    updated = transaction
    try:
        if "direction" in values:
            updated = replace(updated, direction=direction(values["direction"]))
        if "amount_vnd" in values:
            updated = replace(updated, amount_vnd=amount_vnd(values["amount_vnd"]))
        if "occurred_at" in values:
            updated = replace(updated, occurred_at=normalize_instant(values["occurred_at"]))
        if "transaction_code" in values:
            updated = replace(updated, transaction_code=optional_text(values["transaction_code"], MAX_CODE_LENGTH))
        if "bank_name" in values:
            updated = replace(updated, bank_name=optional_text(values["bank_name"], MAX_CODE_LENGTH))
        if "counterparty_name" in values:
            updated = replace(updated, counterparty_name=optional_text(values["counterparty_name"], MAX_NAME_LENGTH))
    except InvalidValue as exc:
        raise invalid_value("transaction", exc) from exc
    if "confirm" in values:
        updated = replace(updated, is_confirmed=bool(values["confirm"]))
    return updated


async def update_transaction(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    transaction_id: UUID,
    if_match: str | None,
    changes: TransactionChanges,
) -> TransactionUpdateResult:
    values = changes.values
    if not set(values) <= ALLOWED_CHANGES:
        raise AppException(ErrorCode.INVALID_REQUEST)
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, EDIT_STATES)
        transaction = await repos.transactions.get(case.id, transaction_id)
        if transaction is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        require_current_version(if_match, transaction.version)
        updated = _apply_scalar_changes(transaction, values)
        if values.get("counterparty_account") is not None:
            try:
                account = validate_confirmed_value("recipient.account_number", values["counterparty_account"])
            except InvalidValue as exc:
                raise invalid_value("counterparty_account", exc) from exc
            identity = bank_account_identity(account["account_number"], account["bank_code"])
            entity = await repos.entities.upsert(
                EntityType.BANK_ACCOUNT,
                runtime.fingerprint(identity.normalized),
                identity.masked,
            )
            updated = replace(updated, counterparty_entity_id=entity.id)
        elif "counterparty_account" in values:
            updated = replace(updated, counterparty_entity_id=None)
        saved = await repos.transactions.save(updated)
        await move_case(repos, case, status_after_edit(case.status), runtime)
        transactions = await repos.transactions.list(case.id)
        views = await transaction_views(repos, [saved])
        return TransactionUpdateResult(
            transaction=views[0],
            totals=totals_view(calculate_totals(transactions)),
        )
