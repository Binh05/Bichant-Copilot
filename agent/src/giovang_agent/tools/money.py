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


_DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]
_GROUPS = ["", "nghìn", "triệu"]


def _three_digits(n: int, *, leading: bool) -> str:
    hundreds, tens, units = n // 100, n // 10 % 10, n % 10
    words = []
    if not leading or hundreds:
        words += [_DIGITS[hundreds], "trăm"]
    if tens == 0:
        if units and words:
            words.append("linh")
    elif tens == 1:
        words.append("mười")
    else:
        words += [_DIGITS[tens], "mươi"]
    if units:
        if units == 1 and tens >= 2:
            words.append("mốt")
        elif units == 5 and tens >= 1:
            words.append("lăm")
        else:
            words.append(_DIGITS[units])
    return " ".join(words)


def _number_words(n: int) -> str:
    if n >= 1_000_000_000:
        billions, rest = divmod(n, 1_000_000_000)
        head = _number_words(billions) + " tỷ"
        return head if rest == 0 else head + " " + _number_words_tail(rest)
    return _number_words_tail(n, leading=True)


def _number_words_tail(n: int, *, leading: bool = False) -> str:
    """Phần dưới một tỷ. Không phải nhóm đầu thì nhóm 0 trăm đọc là "không trăm"."""
    groups = [n // 1_000_000 % 1000, n // 1000 % 1000, n % 1000]
    words = []
    for i, g in enumerate(groups):
        if g == 0:
            continue
        words.append(_three_digits(g, leading=leading and not words))
        if _GROUPS[2 - i]:
            words.append(_GROUPS[2 - i])
    return " ".join(words)


def vnd_in_words(amount: int) -> str:
    """6440000 -> "Sáu triệu bốn trăm bốn mươi nghìn đồng". Dùng cho đơn in, theo cách viết số tiền bằng chữ."""
    if amount < 0:
        raise ValueError("amount must not be negative")
    text = "không" if amount == 0 else _number_words(amount)
    return text[0].upper() + text[1:] + " đồng"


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
