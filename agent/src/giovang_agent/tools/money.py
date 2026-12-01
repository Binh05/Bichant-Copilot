"""Tính thiệt hại (F-05). Tiền do code tính, không do model.

Một giao dịch được tính khi có chiều, số tiền và vai trò thuộc `COUNTED_ROLES`.
- Con số chính thức (`confirmed_only=True`): chiều, số tiền và vai trò đều đã được người dùng
  xác nhận. Đây là con số duy nhất được vào hồ sơ.
- Con số tạm tính: dùng gợi ý của bộ đọc. Vai trò chưa rõ vẫn được tính, chỉ bỏ dòng mà
  bộ đọc hoặc người dùng đã nói là không liên quan hoặc bản trùng.
"""

from collections.abc import Iterable

from ..schemas import (
    COUNTED_ROLES,
    EXCLUDED_ROLES,
    DamageSummary,
    Direction,
    ExclusionReason,
    Extracted,
    Transaction,
)

UNKNOWN_COUNTERPARTY = "unknown"


def format_vnd(amount: int) -> str:
    """6440000 -> "6.440.000đ"."""
    return f"{amount:,}".replace(",", ".") + "đ"


def field_ready(field: Extracted, *, confirmed_only: bool) -> bool:
    return field.value is not None and (field.confirmed or not confirmed_only)


def is_in_case(tx: Transaction) -> bool:
    """Dòng chưa bị bỏ khỏi vụ (không liên quan, bản trùng)."""
    return tx.role.value not in EXCLUDED_ROLES


def exclusion_reason(tx: Transaction, *, confirmed_only: bool) -> ExclusionReason | None:
    if not is_in_case(tx):
        return ExclusionReason.NOT_COUNTED
    if tx.direction.value is None or tx.amount_vnd.value is None:
        return ExclusionReason.MISSING_DATA
    if confirmed_only and not (
        tx.direction.confirmed
        and tx.amount_vnd.confirmed
        and tx.role.confirmed
        and tx.role.value in COUNTED_ROLES
    ):
        return ExclusionReason.UNCONFIRMED
    return None


def select_counted(
    transactions: Iterable[Transaction], *, confirmed_only: bool
) -> tuple[list[Transaction], dict[str, ExclusionReason]]:
    """Tập giao dịch được tính tiền. Dùng chung cho thiệt hại, dòng thời gian và lớp chặn."""
    counted: list[Transaction] = []
    excluded: dict[str, ExclusionReason] = {}
    for tx in transactions:
        reason = exclusion_reason(tx, confirmed_only=confirmed_only)
        if reason is None:
            counted.append(tx)
        else:
            excluded[tx.id] = reason
    return counted, excluded


def counterparty_key(tx: Transaction, *, confirmed_only: bool) -> str | None:
    """Số tài khoản nhận, chỉ khi đủ điều kiện hiện trong số liệu (R2)."""
    field = tx.counterparty_account
    return field.value if field_ready(field, confirmed_only=confirmed_only) else None


def compute_damage(transactions: Iterable[Transaction], *, confirmed_only: bool = True) -> DamageSummary:
    """Thiệt hại = tổng chuyển đi - tổng nhận về của các giao dịch được tính, không âm (G5)."""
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


def is_fully_confirmed(transactions: Iterable[Transaction]) -> bool:
    """Mọi dòng còn trong vụ đều đã đủ điều kiện vào con số chính thức."""
    _, excluded = select_counted(transactions, confirmed_only=True)
    return all(reason == ExclusionReason.NOT_COUNTED for reason in excluded.values())
