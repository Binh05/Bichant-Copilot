"""Tính thiệt hại (F-05). Tiền do code tính, không do model.

Một giao dịch được tính khi:
- còn trong vụ (chưa bị đánh dấu trùng, không bị nói là không liên quan),
- có chiều và số tiền,
- không phải bản ghi phụ của một cụm nghi trùng chưa được trả lời,
- ở chế độ chính thức (`confirmed_only=True`): chiều, số tiền và "thuộc vụ lừa" đã được xác nhận.
"""

from collections.abc import Iterable

from ..schemas import DamageSummary, Direction, ExclusionReason, Extracted, Transaction
from .dedupe import unresolved_duplicate_ids

UNKNOWN_COUNTERPARTY = "unknown"


def format_vnd(amount: int) -> str:
    """6440000 -> "6.440.000đ"."""
    return f"{amount:,}".replace(",", ".") + "đ"


def field_ready(field: Extracted, *, confirmed_only: bool) -> bool:
    return field.value is not None and (field.confirmed or not confirmed_only)


def exclusion_reason(
    tx: Transaction, *, confirmed_only: bool, pending_duplicates: set[str]
) -> ExclusionReason | None:
    if tx.duplicate_of is not None:
        return ExclusionReason.DUPLICATE
    if tx.related.value is False:
        return ExclusionReason.NOT_RELATED
    if tx.direction.value is None or tx.amount_vnd.value is None:
        return ExclusionReason.MISSING_DATA
    if tx.id in pending_duplicates:
        return ExclusionReason.POSSIBLE_DUPLICATE
    if confirmed_only and not (
        tx.direction.confirmed
        and tx.amount_vnd.confirmed
        and tx.related.confirmed
        and tx.related.value is True
    ):
        return ExclusionReason.UNCONFIRMED
    return None


def select_counted(
    transactions: Iterable[Transaction], *, confirmed_only: bool
) -> tuple[list[Transaction], dict[str, ExclusionReason]]:
    """Tập giao dịch được tính tiền. Dùng chung cho thiệt hại, dòng thời gian và lớp chặn."""
    txs = list(transactions)
    pending = unresolved_duplicate_ids(txs)
    counted: list[Transaction] = []
    excluded: dict[str, ExclusionReason] = {}
    for tx in txs:
        reason = exclusion_reason(tx, confirmed_only=confirmed_only, pending_duplicates=pending)
        if reason is None:
            counted.append(tx)
        else:
            excluded[tx.id] = reason
    return counted, excluded


def counterparty_key(tx: Transaction, *, confirmed_only: bool) -> str | None:
    """Số tài khoản nhận, chỉ khi đủ điều kiện hiện trong số liệu (R2)."""
    field = tx.counterparty_account
    return field.value if field_ready(field, confirmed_only=confirmed_only) else None


def compute_damage(
    transactions: Iterable[Transaction], *, confirmed_only: bool = True
) -> DamageSummary:
    """Thiệt hại = tổng chuyển đi - tổng nhận về của các giao dịch được tính, không âm (G5).

    Mặc định là con số chính thức cho hồ sơ. `confirmed_only=False` cho con số tạm tính.
    """
    counted, excluded = select_counted(transactions, confirmed_only=confirmed_only)
    total_out = 0
    total_in = 0
    out_by_counterparty: dict[str, int] = {}
    for tx in counted:
        amount = tx.amount_vnd.value
        if tx.direction.value == Direction.OUT:
            total_out += amount
            key = counterparty_key(tx, confirmed_only=confirmed_only) or UNKNOWN_COUNTERPARTY
            out_by_counterparty[key] = out_by_counterparty.get(key, 0) + amount
        else:
            total_in += amount

    return DamageSummary(
        confirmed_only=confirmed_only,
        total_out_vnd=total_out,
        total_in_vnd=total_in,
        net_loss_vnd=max(0, total_out - total_in),
        counted_transaction_ids=[tx.id for tx in counted],
        excluded_transaction_ids=list(excluded),
        excluded_reasons=excluded,
        out_by_counterparty_vnd=out_by_counterparty,
    )
