from collections.abc import Iterable
from dataclasses import dataclass

from app.features.casework.domain.records import Transaction
from app.features.casework.domain.states import Direction


@dataclass(frozen=True, slots=True)
class Totals:
    total_outgoing_vnd: int
    total_incoming_vnd: int

    @property
    def loss_vnd(self) -> int:
        return max(self.total_outgoing_vnd - self.total_incoming_vnd, 0)


def totals_of(movements: Iterable[tuple[Direction, int]]) -> Totals:
    outgoing = 0
    incoming = 0
    for direction, amount_vnd in movements:
        if direction is Direction.OUTGOING:
            outgoing += amount_vnd
        else:
            incoming += amount_vnd
    return Totals(total_outgoing_vnd=outgoing, total_incoming_vnd=incoming)


def calculate_totals(transactions: Iterable[Transaction]) -> Totals:
    return totals_of(
        (transaction.direction, transaction.amount_vnd)
        for transaction in transactions
        if transaction.is_confirmed
    )
