"""Tìm chỗ thiếu và chọn câu hỏi bù (F-04).

Code quyết định thiếu gì và hỏi gì. Model chỉ viết lời cho câu hỏi đã được chọn.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from itertools import combinations

from ..schemas import MAX_QUESTIONS_PER_CASE, Confidence, Direction, Evidence, Gap, GapKind, Transaction
from .dedupe import CONSISTENCY_FIELDS, TIME_TOLERANCE, find_duplicate_images, ref_key, values_disagree

FIELD_SEVERITY: dict[str, int] = {
    "direction": 3,
    "amount_vnd": 3,
    "occurred_at": 3,
    "transaction_ref": 2,
    "counterparty_account": 2,
    "counterparty_bank": 2,
    "own_bank": 2,
}

# Giả định G7: ngân hàng cần những trường này để tra soát giao dịch chuyển đi.
REQUIRED_BY_DIRECTION: dict[Direction, tuple[str, ...]] = {
    Direction.OUT: (
        "amount_vnd",
        "occurred_at",
        "transaction_ref",
        "counterparty_account",
        "counterparty_bank",
        "own_bank",
    ),
    Direction.IN: ("amount_vnd", "occurred_at"),
}
REQUIRED_WHEN_DIRECTION_UNKNOWN: tuple[str, ...] = ("direction", "amount_vnd", "occurred_at")

_KIND_ORDER = {
    GapKind.CONFLICT: 0,
    GapKind.POSSIBLE_DUPLICATE: 1,
    GapKind.MISSING: 2,
    GapKind.LOW_CONFIDENCE: 3,
    GapKind.DUPLICATE_IMAGE: 4,
}


def _field_gaps(tx: Transaction) -> list[Gap]:
    required = REQUIRED_BY_DIRECTION.get(tx.direction.value, REQUIRED_WHEN_DIRECTION_UNKNOWN)
    gaps: list[Gap] = []
    for name in required:
        field = getattr(tx, name)
        # Người dùng đã xác nhận (kể cả xác nhận "không có") thì không hỏi nữa.
        if field.confirmed:
            continue
        if field.value is None:
            kind = GapKind.MISSING
        elif field.confidence == Confidence.LOW:
            kind = GapKind.LOW_CONFIDENCE
        else:
            continue
        gaps.append(
            Gap(
                kind=kind,
                code=f"{kind}:{tx.id}:{name}",
                severity=FIELD_SEVERITY[name],
                field=name,
                transaction_ids=[tx.id],
                evidence_ids=list(tx.source_image_ids),
            )
        )
    return gaps


def _same_ref_gaps(transactions: Sequence[Transaction]) -> list[Gap]:
    by_ref: dict[str, list[Transaction]] = defaultdict(list)
    for tx in transactions:
        key = ref_key(tx)
        if key is not None:
            by_ref[key].append(tx)

    gaps: list[Gap] = []
    for ref, group in by_ref.items():
        if len(group) < 2:
            continue
        ids = [tx.id for tx in group]
        evidence_ids = [s for tx in group for s in tx.source_image_ids]
        conflicting = [
            name
            for name in CONSISTENCY_FIELDS
            if values_disagree(name, [getattr(tx, name).value for tx in group])
        ]
        for name in conflicting:
            gaps.append(
                Gap(
                    kind=GapKind.CONFLICT,
                    code=f"conflict:{ref}:{name}",
                    severity=3,
                    field=name,
                    transaction_ids=ids,
                    evidence_ids=evidence_ids,
                )
            )
        if not conflicting:
            # Số liệu khớp nhưng chưa được gộp: nguy cơ tính tiền hai lần.
            gaps.append(
                Gap(
                    kind=GapKind.POSSIBLE_DUPLICATE,
                    code=f"possible_duplicate:{'+'.join(ids)}",
                    severity=3,
                    transaction_ids=ids,
                    evidence_ids=evidence_ids,
                )
            )
    return gaps


def _near_duplicate_gaps(transactions: Sequence[Transaction]) -> list[Gap]:
    """Hai giao dịch cùng chiều, cùng số tiền, cách nhau ≤ 2 phút, không có mã để phân biệt."""
    gaps: list[Gap] = []
    for a, b in combinations(transactions, 2):
        if ref_key(a) is not None and ref_key(b) is not None:
            continue  # có đủ mã: khác mã là hai giao dịch, cùng mã đã xử lý ở trên
        if a.direction.value is None or a.direction.value != b.direction.value:
            continue
        if a.amount_vnd.value is None or a.amount_vnd.value != b.amount_vnd.value:
            continue
        ta, tb = a.occurred_at.value, b.occurred_at.value
        if ta is None or tb is None or abs(ta - tb) > TIME_TOLERANCE:
            continue
        gaps.append(
            Gap(
                kind=GapKind.POSSIBLE_DUPLICATE,
                code=f"possible_duplicate:{a.id}+{b.id}",
                severity=3,
                transaction_ids=[a.id, b.id],
                evidence_ids=[*a.source_image_ids, *b.source_image_ids],
            )
        )
    return gaps


def find_gaps(transactions: Iterable[Transaction], evidence: Iterable[Evidence] = ()) -> list[Gap]:
    """Mọi chỗ thiếu của một vụ. Gọi sau `merge_transactions`."""
    txs = list(transactions)
    gaps: list[Gap] = []
    for tx in txs:
        gaps.extend(_field_gaps(tx))
    gaps.extend(_same_ref_gaps(txs))
    gaps.extend(_near_duplicate_gaps(txs))
    gaps.extend(find_duplicate_images(evidence))
    return sorted(gaps, key=lambda g: (-g.severity, _KIND_ORDER[g.kind], g.code))


def select_questions(
    gaps: Iterable[Gap],
    asked_gap_codes: Iterable[str] = (),
    *,
    limit: int = MAX_QUESTIONS_PER_CASE,
) -> list[Gap]:
    """Chọn chỗ thiếu cần hỏi. Tổng số câu hỏi của một vụ không vượt `limit` (R4)."""
    asked = set(asked_gap_codes)
    remaining = max(0, limit - len(asked))
    candidates = [g for g in gaps if g.askable and g.code not in asked]
    candidates.sort(key=lambda g: (-g.severity, _KIND_ORDER[g.kind], g.code))
    return candidates[:remaining]
