"""Ảnh trùng và bản ghi cùng mã giao dịch.

Phần nhận ra "hai ảnh là cùng một lần chuyển" do bộ đọc (LLM) làm khi nhìn cả vụ.
Code chỉ giữ hai quy tắc không cần phán đoán:
- Cùng nội dung ảnh (SHA-256) là ảnh trùng.
- Cùng mã giao dịch là một giao dịch, vì mã do ngân hàng cấp là duy nhất. Lưới an toàn này
  bắt trường hợp bộ đọc tách một giao dịch thành hai dòng, hoặc ảnh được tải lên ở hai lần.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import timedelta

from ..schemas import (
    EXTRACTED_TX_FIELDS,
    Confidence,
    Evidence,
    Extracted,
    Gap,
    GapKind,
    Transaction,
    TxRole,
)

TIME_TOLERANCE = timedelta(minutes=2)

CONFLICT_FIELDS: tuple[str, ...] = (
    "direction",
    "amount_vnd",
    "counterparty_account",
    "occurred_at",
    "own_bank",
    "counterparty_bank",
    "role",
)

_CONFIDENCE_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


def ref_key(tx: Transaction) -> str | None:
    ref = tx.transaction_ref.value
    return ref.upper() if ref else None


def values_disagree(field_name: str, values: Sequence) -> bool:
    present = [v for v in values if v is not None]
    if len(present) < 2:
        return False
    if field_name == "occurred_at":
        return max(present) - min(present) > TIME_TOLERANCE
    return len(set(present)) > 1


def find_duplicate_images(evidence: Iterable[Evidence]) -> list[Gap]:
    by_hash: dict[str, list[str]] = defaultdict(list)
    for item in evidence:
        by_hash[item.sha256].append(item.id)
    return [
        Gap(
            kind=GapKind.DUPLICATE_IMAGE,
            code=f"duplicate_image:{ids[0]}",
            severity=1,
            evidence_ids=ids,
            askable=False,
        )
        for ids in by_hash.values()
        if len(ids) > 1
    ]


def _rank(field: Extracted, index: int) -> tuple:
    return (field.confirmed, field.value is not None, _CONFIDENCE_RANK[field.confidence], -index)


def _best(fields: list[Extracted]) -> Extracted:
    return max(enumerate(fields), key=lambda item: _rank(item[1], item[0]))[1]


def _earliest_time(fields: list[Extracted]) -> Extracted:
    """Tiền đi lúc bấm lệnh: biên lai ghi giờ sớm hơn sao kê. Giờ đã xác nhận luôn thắng."""
    confirmed = [f for f in fields if f.confirmed and f.value is not None]
    if confirmed:
        return _best(confirmed)
    present = [f for f in fields if f.value is not None]
    if not present:
        return _best(fields)
    return min(present, key=lambda f: f.value)


def _merged_role(fields: list[Extracted]) -> Extracted:
    """Một bản sao bị bỏ chọn không được làm mất cả giao dịch: ưu tiên vai trò được tính tiền."""
    confirmed = [f for f in fields if f.confirmed and f.value not in (None, TxRole.DUPLICATE)]
    if confirmed:
        return _best(confirmed)
    counted = [f for f in fields if f.value in (TxRole.SCAM_TRANSFER, TxRole.BAIT_RECEIVED)]
    candidates = counted or [f for f in fields if f.value != TxRole.DUPLICATE] or fields
    return _best(candidates)


def _merge_group(group: list[Transaction]) -> Transaction:
    updates: dict = {}
    for name in EXTRACTED_TX_FIELDS:
        fields = [getattr(tx, name) for tx in group]
        if name == "occurred_at":
            chosen = _earliest_time(fields)
        elif name == "role":
            chosen = _merged_role(fields)
        else:
            chosen = _best(fields)
        updates[name] = chosen.model_copy()

    conflicts = [
        name
        for name in CONFLICT_FIELDS
        if name != "role" and values_disagree(name, [getattr(tx, name).value for tx in group])
    ]
    updates["conflicting_fields"] = list(dict.fromkeys([*conflicts, *(f for tx in group for f in tx.conflicting_fields)]))
    updates["source_image_ids"] = list(dict.fromkeys(s for tx in group for s in tx.source_image_ids))
    updates["reader_doubts"] = [d for tx in group for d in tx.reader_doubts][:8]
    return group[0].model_copy(update=updates)


def merge_transactions(transactions: Iterable[Transaction]) -> list[Transaction]:
    """Gộp mã cùng ngân hàng. Một mã xuất hiện ở nhiều ngân hàng không đủ để gộp."""
    rows = list(transactions)
    issuers: dict[str, set] = defaultdict(set)
    for tx in rows:
        if (ref := ref_key(tx)) is not None and tx.own_bank.value is not None:
            issuers[ref].add(tx.own_bank.value)
    groups: dict[tuple, list[Transaction]] = {}
    ordered: list[list[Transaction]] = []
    for tx in rows:
        ref = ref_key(tx)
        if ref is None:
            ordered.append([tx])
            continue
        issuer = tx.own_bank.value
        banks = issuers.get(ref, set())
        if issuer is None and len(banks) > 1:
            ordered.append([tx])
            continue
        key = (issuer or next(iter(banks), None), ref)
        if key in groups:
            groups[key].append(tx)
        else:
            groups[key] = [tx]
            ordered.append(groups[key])
    return [group[0] if len(group) == 1 else _merge_group(group) for group in ordered]
