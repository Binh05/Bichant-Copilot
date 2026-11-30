"""Ảnh trùng và giao dịch trùng.

Một giao dịch thường xuất hiện trên nhiều ảnh (biên lai và sao kê). Nếu không gộp,
tiền bị tính hai lần.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import timedelta

from ..schemas import EXTRACTED_TX_FIELDS, Confidence, Evidence, Extracted, Gap, GapKind, Transaction

TIME_TOLERANCE = timedelta(minutes=2)

# Các trường phải khớp thì mới coi hai bản ghi cùng mã là một giao dịch.
CONSISTENCY_FIELDS: tuple[str, ...] = ("direction", "amount_vnd", "counterparty_account", "occurred_at")

_CONFIDENCE_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


def ref_key(tx: Transaction) -> str | None:
    ref = tx.transaction_ref.value
    return ref.upper() if ref else None


def values_disagree(field_name: str, values: Sequence) -> bool:
    """So sánh giá trị đã có của cùng một trường. Thời gian được lệch tối đa 2 phút."""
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


def _best(fields: list[Extracted]) -> Extracted:
    """Ưu tiên trường đã xác nhận, rồi trường có giá trị, rồi mức chắc chắn cao."""
    return max(
        fields,
        key=lambda f: (f.confirmed, f.value is not None, _CONFIDENCE_RANK[f.confidence]),
    )


def _consistent(group: list[Transaction]) -> bool:
    return not any(
        values_disagree(name, [getattr(tx, name).value for tx in group]) for name in CONSISTENCY_FIELDS
    )


def _merge_group(group: list[Transaction]) -> Transaction:
    updates = {name: _best([getattr(tx, name) for tx in group]).model_copy() for name in EXTRACTED_TX_FIELDS}
    sources: list[str] = []
    for tx in group:
        sources.extend(s for s in tx.source_image_ids if s not in sources)
    updates["source_image_ids"] = sources
    return group[0].model_copy(update=updates)


def merge_transactions(transactions: Iterable[Transaction]) -> list[Transaction]:
    """Gộp các bản ghi cùng mã giao dịch nếu số liệu khớp.

    Bản ghi cùng mã mà số liệu khác nhau được giữ nguyên; `find_gaps` sẽ báo mâu thuẫn.
    Bản ghi không có mã không bao giờ tự gộp; `find_gaps` sẽ hỏi người dùng.
    Thứ tự kết quả theo lần xuất hiện đầu tiên.
    """
    groups: dict[str, list[Transaction]] = {}
    ordered: list[list[Transaction]] = []
    for tx in transactions:
        key = ref_key(tx)
        if key is None:
            ordered.append([tx])
        elif key in groups:
            groups[key].append(tx)
        else:
            groups[key] = [tx]
            ordered.append(groups[key])

    merged: list[Transaction] = []
    for group in ordered:
        if len(group) == 1:
            merged.append(group[0])
        elif _consistent(group):
            merged.append(_merge_group(group))
        else:
            merged.extend(group)
    return merged
