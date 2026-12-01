"""Tìm chỗ thiếu và chọn câu hỏi bù (F-04).

Code quyết định thiếu gì và hỏi gì. Model chỉ viết lời cho câu hỏi đã được chọn.
Mã chỗ thiếu chỉ chứa id do backend sinh và tên trường do code đặt, không chứa giá trị
đọc từ ảnh, nên có thể đưa vào prompt của agent.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime

from ..schemas import (
    MAX_QUESTIONS_PER_CASE,
    Confidence,
    Direction,
    Evidence,
    Gap,
    GapKind,
    Question,
    Transaction,
)
from ._time import is_future, require_aware
from .dedupe import find_duplicate_images, is_active, possible_duplicate_clusters

FIELD_SEVERITY: dict[str, int] = {
    "direction": 3,
    "amount_vnd": 3,
    "occurred_at": 3,
    "transaction_ref": 2,
    "counterparty_account": 2,
    "counterparty_bank": 2,
    "own_bank": 2,
}

# Ba trường này không được phép "xác nhận là không có": thiếu thì không tính được tiền và hạn.
MUST_HAVE_FIELDS: tuple[str, ...] = ("direction", "amount_vnd", "occurred_at")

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
REQUIRED_WHEN_DIRECTION_UNKNOWN: tuple[str, ...] = MUST_HAVE_FIELDS

_KIND_ORDER = {
    GapKind.CONFLICT: 0,
    GapKind.POSSIBLE_DUPLICATE: 1,
    GapKind.IMPLAUSIBLE: 2,
    GapKind.MISSING: 3,
    GapKind.LOW_CONFIDENCE: 4,
    GapKind.DUPLICATE_IMAGE: 5,
}


def _sort_key(gap: Gap) -> tuple:
    return (-gap.severity, _KIND_ORDER[gap.kind], gap.code)


def _gap(kind: GapKind, tx: Transaction, field: str, severity: int) -> Gap:
    return Gap(
        kind=kind,
        code=f"{kind}:{tx.id}:{field}",
        severity=severity,
        field=field,
        transaction_ids=[tx.id],
        evidence_ids=list(tx.source_image_ids),
    )


def _field_gaps(tx: Transaction, now: datetime) -> list[Gap]:
    required = REQUIRED_BY_DIRECTION.get(tx.direction.value, REQUIRED_WHEN_DIRECTION_UNKNOWN)
    gaps: list[Gap] = []
    for name in required:
        field = getattr(tx, name)
        severity = FIELD_SEVERITY[name]
        if field.value is None:
            # "Không có mã giao dịch" là câu trả lời hợp lệ; "không có số tiền" thì không.
            if field.confirmed and name not in MUST_HAVE_FIELDS:
                continue
            gaps.append(_gap(GapKind.MISSING, tx, name, severity))
        elif field.confirmed:
            continue
        elif name == "occurred_at" and is_future(field.value, now):
            gaps.append(_gap(GapKind.IMPLAUSIBLE, tx, name, 3))
        elif field.confidence == Confidence.LOW:
            gaps.append(_gap(GapKind.LOW_CONFIDENCE, tx, name, severity))
    return gaps


def _conflict_gaps(tx: Transaction) -> list[Gap]:
    gaps = []
    for name in tx.conflicting_fields:
        if getattr(tx, name).confirmed:
            continue  # người dùng đã chọn giá trị đúng
        severity = FIELD_SEVERITY.get(name, 2)
        if name == "occurred_at":
            severity = 2  # sao kê hay ghi giờ hạch toán, lệch giờ ít ảnh hưởng tiền
        gaps.append(_gap(GapKind.CONFLICT, tx, name, severity))
    return gaps


def _duplicate_gaps(transactions: Sequence[Transaction]) -> list[Gap]:
    gaps = []
    for cluster in possible_duplicate_clusters(transactions):
        ids = [tx.id for tx in cluster]
        gaps.append(
            Gap(
                kind=GapKind.POSSIBLE_DUPLICATE,
                code=f"possible_duplicate:{'+'.join(ids)}",
                severity=3,
                transaction_ids=ids,
                evidence_ids=list(dict.fromkeys(s for tx in cluster for s in tx.source_image_ids)),
            )
        )
    return gaps


def find_gaps(
    transactions: Iterable[Transaction],
    evidence: Iterable[Evidence] = (),
    *,
    now: datetime,
) -> list[Gap]:
    """Mọi chỗ thiếu của một vụ. Gọi sau `merge_transactions`.

    Bỏ qua giao dịch đã đánh dấu trùng hoặc không liên quan.
    """
    require_aware(now)
    txs = [tx for tx in transactions if is_active(tx)]
    gaps: list[Gap] = []
    for tx in txs:
        gaps.extend(_field_gaps(tx, now))
        gaps.extend(_conflict_gaps(tx))
    gaps.extend(_duplicate_gaps(txs))
    gaps.extend(find_duplicate_images(evidence))
    return sorted(gaps, key=_sort_key)


def select_questions(
    gaps: Iterable[Gap],
    asked: Sequence[Question] = (),
    *,
    limit: int = MAX_QUESTIONS_PER_CASE,
) -> list[Gap]:
    """Chọn chỗ thiếu cần hỏi.

    `asked` là toàn bộ câu hỏi đã tạo cho vụ (`CaseState.questions`), kể cả câu đã trả lời
    hoặc bỏ qua. Tổng số câu của một vụ không vượt `limit` (R4).
    """
    asked_codes = {q.gap_code for q in asked}
    remaining = max(0, limit - len(asked))
    candidates = [g for g in gaps if g.askable and g.code not in asked_codes]
    candidates.sort(key=_sort_key)
    return candidates[:remaining]
