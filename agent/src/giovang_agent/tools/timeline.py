"""Dòng thời gian giao dịch (F-05)."""

from collections.abc import Iterable
from datetime import datetime

from ..schemas import Direction, Timeline, TimelineEntry, Transaction
from ._time import is_future, require_aware, to_vn
from .dedupe import is_active
from .money import counterparty_key, field_ready, select_counted


def build_timeline(transactions: Iterable[Transaction], *, confirmed_only: bool = True) -> Timeline:
    """Sắp các giao dịch được tính tiền theo giờ, kèm số tiền ròng đã mất tính đến lúc đó.

    Dùng đúng tập giao dịch của `compute_damage`. Giao dịch được tính nhưng chưa có giờ
    (hoặc giờ chưa xác nhận) nằm trong `untimed_transaction_ids`, không bị bỏ lặng lẽ.
    """
    counted, _ = select_counted(transactions, confirmed_only=confirmed_only)
    timed = [tx for tx in counted if field_ready(tx.occurred_at, confirmed_only=confirmed_only)]
    untimed = [tx.id for tx in counted if not field_ready(tx.occurred_at, confirmed_only=confirmed_only)]
    timed.sort(key=lambda tx: (tx.occurred_at.value, tx.id))

    running = 0
    entries: list[TimelineEntry] = []
    for tx in timed:
        amount = tx.amount_vnd.value
        running += amount if tx.direction.value == Direction.OUT else -amount
        entries.append(
            TimelineEntry(
                transaction_id=tx.id,
                occurred_at=to_vn(tx.occurred_at.value),
                direction=tx.direction.value,
                amount_vnd=amount,
                counterparty_account=counterparty_key(tx, confirmed_only=confirmed_only),
                running_net_out_vnd=running,
            )
        )
    return Timeline(entries=entries, untimed_transaction_ids=untimed)


def last_outgoing_at(
    transactions: Iterable[Transaction],
    *,
    now: datetime,
    include_unknown_direction: bool = True,
) -> datetime | None:
    """Thời điểm có thể là lần chuyển tiền đi gần nhất. Dùng cho kế hoạch và điểm khẩn.

    Dùng cả dữ liệu chưa xác nhận, vì việc gấp phải hiện trước khi người dùng xác nhận xong.
    Giao dịch chưa rõ chiều được coi là có thể chuyển đi. Giờ ở tương lai bị bỏ qua (đọc nhầm).
    """
    require_aware(now)
    times = [
        tx.occurred_at.value
        for tx in transactions
        if is_active(tx)
        and tx.occurred_at.value is not None
        and not is_future(tx.occurred_at.value, now)
        and (
            tx.direction.value == Direction.OUT
            or (include_unknown_direction and tx.direction.value is None)
        )
    ]
    return max(times, default=None)
