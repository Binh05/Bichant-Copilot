"""Tính thiệt hại (F-05). Tiền do code tính, không do model."""

from collections.abc import Iterable

from ..schemas import DamageSummary, Direction, Extracted, Transaction

UNKNOWN_COUNTERPARTY = "unknown"


def format_vnd(amount: int) -> str:
    """6440000 -> "6.440.000đ"."""
    return f"{amount:,}".replace(",", ".") + "đ"


def field_ready(field: Extracted, *, confirmed_only: bool) -> bool:
    return field.value is not None and (field.confirmed or not confirmed_only)


def is_countable(tx: Transaction, *, confirmed_only: bool = True) -> bool:
    return field_ready(tx.direction, confirmed_only=confirmed_only) and field_ready(
        tx.amount_vnd, confirmed_only=confirmed_only
    )


def compute_damage(
    transactions: Iterable[Transaction], *, confirmed_only: bool = True
) -> DamageSummary:
    """Thiệt hại = tổng chuyển đi - tổng nhận lại, không âm (giả định G5).

    Mặc định chỉ tính trường đã xác nhận (R2). Dùng `confirmed_only=False`
    để xem trước khi người dùng chưa xác nhận.
    """
    total_out = 0
    total_in = 0
    counted: list[str] = []
    excluded: list[str] = []
    out_by_counterparty: dict[str, int] = {}

    for tx in transactions:
        if not is_countable(tx, confirmed_only=confirmed_only):
            excluded.append(tx.id)
            continue
        counted.append(tx.id)
        amount = tx.amount_vnd.value
        if tx.direction.value == Direction.OUT:
            total_out += amount
            key = tx.counterparty_account.value or UNKNOWN_COUNTERPARTY
            out_by_counterparty[key] = out_by_counterparty.get(key, 0) + amount
        else:
            total_in += amount

    return DamageSummary(
        total_out_vnd=total_out,
        total_in_vnd=total_in,
        net_loss_vnd=max(0, total_out - total_in),
        counted_transaction_ids=counted,
        excluded_transaction_ids=excluded,
        out_by_counterparty_vnd=out_by_counterparty,
    )
