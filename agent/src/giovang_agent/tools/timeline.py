"""Dòng thời gian giao dịch (F-05)."""

from collections.abc import Iterable
from datetime import datetime

from ..schemas import Direction, TimelineEntry, Transaction
from .money import field_ready, is_countable


def build_timeline(
    transactions: Iterable[Transaction], *, confirmed_only: bool = True
) -> list[TimelineEntry]:
    """Sắp giao dịch theo thời gian, kèm số tiền ròng đã mất tính đến thời điểm đó.

    Giao dịch thiếu chiều, số tiền hoặc thời gian bị bỏ qua.
    """
    usable = [
        tx
        for tx in transactions
        if is_countable(tx, confirmed_only=confirmed_only)
        and field_ready(tx.occurred_at, confirmed_only=confirmed_only)
    ]
    usable.sort(key=lambda tx: (tx.occurred_at.value, tx.id))

    running = 0
    entries: list[TimelineEntry] = []
    for tx in usable:
        amount = tx.amount_vnd.value
        running += amount if tx.direction.value == Direction.OUT else -amount
        entries.append(
            TimelineEntry(
                transaction_id=tx.id,
                occurred_at=tx.occurred_at.value,
                direction=tx.direction.value,
                amount_vnd=amount,
                counterparty_account=tx.counterparty_account.value,
                running_net_out_vnd=running,
            )
        )
    return entries


def last_outgoing_at(
    transactions: Iterable[Transaction], *, confirmed_only: bool = False
) -> datetime | None:
    """Thời điểm chuyển tiền đi gần nhất, dùng cho điểm khẩn và hạn trong kế hoạch."""
    times = [
        tx.occurred_at.value
        for tx in transactions
        if tx.direction.value == Direction.OUT
        and field_ready(tx.occurred_at, confirmed_only=confirmed_only)
    ]
    return max(times, default=None)
