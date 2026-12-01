"""Chỗ thiếu của một vụ và giới hạn câu hỏi bù (F-04).

Code liệt kê chỗ thiếu từ ba nguồn không cần phán đoán: trường bắt buộc còn trống hoặc
chắc chắn thấp, bộ đọc tự báo không chắc, các ảnh cùng mã giao dịch ghi khác nhau.
LLM chọn hỏi chỗ nào và viết lời. Code chỉ giữ giới hạn 3 câu.

Mã chỗ thiếu chỉ chứa id do backend sinh và tên trường hoặc lý do dạng enum, không chứa
giá trị đọc từ ảnh, nên có thể đưa vào prompt của agent.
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
from .dedupe import find_duplicate_images
from .money import is_in_case

FIELD_SEVERITY: dict[str, int] = {
    "direction": 3,
    "amount_vnd": 3,
    "occurred_at": 3,
    "role": 3,
    "transaction_ref": 2,
    "counterparty_account": 2,
    "counterparty_bank": 2,
    "own_bank": 2,
}

# Không được phép "xác nhận là không có": thiếu thì không tính được tiền và hạn.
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

_KIND_ORDER = {
    GapKind.CONFLICT: 0,
    GapKind.IMPLAUSIBLE: 1,
    GapKind.UNCERTAIN: 2,
    GapKind.MISSING: 3,
    GapKind.LOW_CONFIDENCE: 4,
    GapKind.DUPLICATE_IMAGE: 5,
}


def _sort_key(gap: Gap) -> tuple:
    return (-gap.severity, _KIND_ORDER[gap.kind], gap.code)


def _gap(kind: GapKind, tx: Transaction, field: str, severity: int, code_tail: str | None = None) -> Gap:
    return Gap(
        kind=kind,
        code=f"{kind}:{tx.id}:{code_tail or field}",
        severity=severity,
        field=field,
        transaction_ids=[tx.id],
        evidence_ids=list(tx.source_image_ids),
    )


def _field_gaps(tx: Transaction, now: datetime) -> list[Gap]:
    required = REQUIRED_BY_DIRECTION.get(tx.direction.value, ("direction", "amount_vnd", "occurred_at"))
    gaps: list[Gap] = []
    for name in required:
        field = getattr(tx, name)
        severity = FIELD_SEVERITY[name]
        if field.value is None:
            if field.confirmed and name not in MUST_HAVE_FIELDS:
                continue  # "không có mã giao dịch" là câu trả lời hợp lệ
            gaps.append(_gap(GapKind.MISSING, tx, name, severity))
        elif field.confirmed:
            continue
        elif name == "occurred_at" and is_future(field.value, now):
            gaps.append(_gap(GapKind.IMPLAUSIBLE, tx, name, 3))
        elif field.confidence == Confidence.LOW:
            gaps.append(_gap(GapKind.LOW_CONFIDENCE, tx, name, severity))
    return gaps


def _doubt_gaps(tx: Transaction) -> list[Gap]:
    gaps = []
    for doubt in tx.reader_doubts:
        field = doubt.field or "role"
        if getattr(tx, field).confirmed:
            continue  # người dùng đã xem và xác nhận
        severity = FIELD_SEVERITY.get(field, 2)
        gaps.append(_gap(GapKind.UNCERTAIN, tx, field, severity, code_tail=f"{field}:{doubt.reason}"))
    return gaps


def _conflict_gaps(tx: Transaction) -> list[Gap]:
    return [
        _gap(GapKind.CONFLICT, tx, name, FIELD_SEVERITY.get(name, 2))
        for name in tx.conflicting_fields
        if not getattr(tx, name).confirmed
    ]


def find_gaps(transactions: Iterable[Transaction], evidence: Iterable[Evidence] = (), *, now: datetime) -> list[Gap]:
    """Mọi chỗ thiếu của một vụ, gấp nhất trước. Bỏ qua dòng không liên quan hoặc bản trùng."""
    require_aware(now)
    gaps: list[Gap] = []
    for tx in transactions:
        if not is_in_case(tx):
            continue
        gaps.extend(_field_gaps(tx, now))
        gaps.extend(_doubt_gaps(tx))
        gaps.extend(_conflict_gaps(tx))
    gaps.extend(find_duplicate_images(evidence))
    unique = {gap.code: gap for gap in gaps}
    return sorted(unique.values(), key=_sort_key)


def questions_left(asked: Sequence[Question], *, limit: int = MAX_QUESTIONS_PER_CASE) -> int:
    return max(0, limit - len(asked))


def question_target(gap: Gap) -> dict:
    """Các trường chỉ chỗ cần sửa, chép sang `Question` khi tạo câu hỏi."""
    return {"field": gap.field, "transaction_ids": list(gap.transaction_ids), "evidence_ids": list(gap.evidence_ids)}


def _target(field: str | None, transaction_ids: Sequence[str]) -> tuple | None:
    return (field, tuple(sorted(transaction_ids))) if field else None


def askable_gaps(gaps: Iterable[Gap], asked: Sequence[Question] = ()) -> list[Gap]:
    """Chỗ thiếu LLM được chọn để hỏi: chưa hỏi, hỏi được. Rỗng khi đã hết lượt (R4).

    Một trường của một giao dịch chỉ hỏi một lần, dù có nhiều mã chỗ thiếu (ví dụ mã giao dịch
    vừa "còn thiếu" vừa "bị cắt"). Chỗ thiếu gấp nhất được giữ, vì `find_gaps` đã sắp xếp.
    """
    if questions_left(asked) == 0:
        return []
    asked_codes = {q.gap_code for q in asked}
    seen = {t for q in asked if (t := _target(q.field, q.transaction_ids))}
    result = []
    for g in gaps:
        target = _target(g.field, g.transaction_ids)
        if not g.askable or g.code in asked_codes or (target and target in seen):
            continue
        if target:
            seen.add(target)
        result.append(g)
    return result


def accept_questions(chosen_codes: Sequence[str], gaps: Iterable[Gap], asked: Sequence[Question] = ()) -> list[str]:
    """Lớp chặn cho lựa chọn của LLM: chỉ giữ mã hợp lệ, không trùng, trong số lượt còn lại."""
    allowed = {g.code for g in askable_gaps(gaps, asked)}
    accepted: list[str] = []
    for code in chosen_codes:
        if code in allowed and code not in accepted:
            accepted.append(code)
    return accepted[: questions_left(asked)]
