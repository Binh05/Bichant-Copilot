from datetime import timedelta
from typing import Final

from app.features.casework.domain.records import Transaction

DUPLICATE_WINDOW: Final = timedelta(minutes=2)


def _compatible_codes(a: str | None, b: str | None) -> bool:
    return not a or not b or a.strip().casefold() == b.strip().casefold()


def _from_separate_evidence(a: Transaction, b: Transaction) -> bool:
    return a.evidence_id is None or b.evidence_id is None or a.evidence_id != b.evidence_id


def same_transaction(a: Transaction, b: Transaction) -> bool:
    return (
        a.direction is b.direction
        and a.amount_vnd == b.amount_vnd
        and abs(a.occurred_at - b.occurred_at) <= DUPLICATE_WINDOW
        and _compatible_codes(
            a.transaction_code or a.suggested_transaction_code,
            b.transaction_code or b.suggested_transaction_code,
        )
        and _compatible_codes(a.bank_name, b.bank_name)
        and _from_separate_evidence(a, b)
    )
