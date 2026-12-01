"""Góc nhìn an toàn của vụ: thứ duy nhất agent được thấy.

Chỉ có số, giờ, enum và id do backend sinh. Không có chữ đọc từ ảnh (`memo`,
`counterparty_name`, giá trị liên hệ), mã giao dịch, số tài khoản, lời kể gốc hay thông tin
nạn nhân. Ảnh của kẻ lừa vì vậy không viết được lệnh cho agent.
"""

from datetime import datetime
from typing import Any

from ..schemas import CaseState, Transaction
from ..tools import case_facts, questions_left
from ..tools._time import to_vn
from ..tools.money import is_in_case

_CORE_FIELDS = ("direction", "amount_vnd", "role")


def fmt_time(moment: datetime | None) -> str | None:
    return to_vn(moment).strftime("%H:%M %d/%m/%Y") if moment else None


def _transaction_view(tx: Transaction) -> dict[str, Any]:
    return {
        "id": tx.id,
        "direction": tx.direction.value,
        "amount_vnd": tx.amount_vnd.value,
        "time": fmt_time(tx.occurred_at.value),
        "role": tx.role.value,
        "in_case": is_in_case(tx),
        "confirmed_by_user": all(getattr(tx, name).confirmed for name in _CORE_FIELDS),
        "own_bank": tx.own_bank.value,
        "counterparty_bank": tx.counterparty_bank.value,
        "has_transaction_ref": tx.transaction_ref.value is not None,
        "has_counterparty_account": tx.counterparty_account.value is not None,
        "evidence_ids": list(tx.source_image_ids),
        "reader_doubts": [f"{d.field or 'row'}:{d.reason}" for d in tx.reader_doubts],
    }


def case_view(state: CaseState, *, now: datetime) -> dict[str, Any]:
    return {
        "now": fmt_time(now),
        "facts": case_facts(state.transactions, now=now).model_dump(mode="json"),
        "transactions": [_transaction_view(tx) for tx in state.transactions],
        "evidence": [
            {"id": e.id, "kind": e.kind, "doc_type": e.doc_type, "read_status": e.read_status} for e in state.evidence
        ],
        "narrative": state.narrative.model_dump(mode="json") if state.narrative else None,
        "questions_asked": [
            {"gap_code": q.gap_code, "answered": q.answered, "skipped": q.skipped} for q in state.questions
        ],
        "questions_left": questions_left(state.questions),
        "plan": [{"id": p.id, "code": p.code, "priority": p.priority, "done": p.done} for p in state.plan],
    }
