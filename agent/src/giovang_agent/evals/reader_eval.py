"""Chấm kết quả của bộ đọc so với `eval/images/<ca>/expected.json`.

Đáp án chỉ dùng để chấm, không bao giờ được đưa vào prompt.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from ..reader import CaseImage
from ..schemas import CaseReading, ReaderTransaction
from ..tools import compute_damage, merge_transactions, to_case_records

TIME_TOLERANCE = timedelta(minutes=2)
FIELDS = (
    "occurred_at",
    "transaction_ref",
    "own_bank",
    "counterparty_account",
    "counterparty_bank",
    "counterparty_name",
    "role",
)


def _norm(value) -> str | None:
    return " ".join(str(value).upper().split()) if value is not None else None


@dataclass
class CaseScore:
    case_id: str
    transactions_expected: int = 0
    transactions_found: int = 0
    field_checks: int = 0
    field_correct: int = 0
    extra_transactions: int = 0
    unrelated_ok: int = 0
    unrelated_expected: int = 0
    doubts_found: int = 0
    doubts_expected: int = 0
    contacts_found: int = 0
    contacts_expected: int = 0
    images_ok: int = 0
    images_expected: int = 0
    loss_expected: int = 0
    loss_read: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def loss_ok(self) -> bool:
        return self.loss_expected == self.loss_read


def load_case(case_dir: Path) -> tuple[list[CaseImage], dict]:
    expected = json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))
    images = [
        CaseImage(image_id=img["image_id"], data=(case_dir / img["file"]).read_bytes(),
                  mime="image/jpeg" if img["file"].lower().endswith((".jpg", ".jpeg")) else "image/png")
        for img in expected["images"]
    ]
    return images, expected


def _same_time(read: datetime | None, expected: dict) -> bool:
    if read is None:
        return expected.get("occurred_at") is None  # ảnh không cho đọc giờ: để trống là đúng
    candidates = [expected["occurred_at"], *(v.get("occurred_at") for v in expected.get("per_image", {}).values())]
    return any(c and abs(read - datetime.fromisoformat(c)) <= TIME_TOLERANCE for c in candidates)


def _match(expected: dict, pool: list[ReaderTransaction]) -> ReaderTransaction | None:
    candidates = [
        tx for tx in pool
        if tx.direction.value == expected["direction"] and tx.amount_vnd.value == expected["amount_vnd"]
    ]
    if not candidates:
        return None
    wanted = set(expected.get("appears_in", []))
    best = max(candidates, key=lambda tx: (len(wanted & set(tx.appears_in)), _same_time(tx.occurred_at.value, expected)))
    pool.remove(best)
    return best


def _check_fields(score: CaseScore, exp: dict, tx: ReaderTransaction) -> None:
    for name in FIELDS:
        score.field_checks += 1
        got = getattr(tx, name).value
        if name == "occurred_at":
            ok = _same_time(got, exp)
        elif name == "role":
            ok = got in exp.get("role_acceptable", [exp["role"]])
        elif name in exp.get("acceptable", {}):
            # Đáp án nhận nhiều giá trị, ví dụ tên ngân hàng hư cấu: để trống hoặc OTHER đều đúng.
            ok = _norm(got) in {_norm(v) for v in exp["acceptable"][name]}
        else:
            ok = _norm(got) == _norm(exp.get(name))
        if ok:
            score.field_correct += 1
        else:
            score.problems.append(f"{exp['id']}.{name}: đọc {got!r}, đúng {exp.get(name)!r}")
    if set(tx.appears_in) != set(exp.get("appears_in", [])):
        score.problems.append(f"{exp['id']}.appears_in: đọc {tx.appears_in}, đúng {exp.get('appears_in')}")


def score_reading(reading: CaseReading, expected: dict) -> CaseScore:
    score = CaseScore(case_id=expected["case_id"])
    pool = list(reading.transactions)
    matched: dict[str, ReaderTransaction] = {}

    for exp in expected["transactions"]:
        score.transactions_expected += 1
        tx = _match(exp, pool)
        if tx is None:
            score.problems.append(f"{exp['id']}: không đọc được giao dịch {exp['direction']} {exp['amount_vnd']}")
            continue
        score.transactions_found += 1
        matched[exp["id"]] = tx
        _check_fields(score, exp, tx)

    for exp in expected.get("unrelated_transactions", []):
        score.unrelated_expected += 1
        tx = _match(exp, pool)
        if tx is None or tx.role.value in exp.get("role_acceptable", ["unrelated"]):
            score.unrelated_ok += 1  # bỏ qua dòng không liên quan cũng đúng
        else:
            score.problems.append(f"{exp['id']}: dòng không liên quan bị gắn vai trò {tx.role.value}")

    score.extra_transactions = len(pool)
    for tx in pool:
        score.problems.append(
            f"giao dịch thừa: {tx.direction.value} {tx.amount_vnd.value} trong {tx.appears_in} (vai trò {tx.role.value})"
        )

    for doubt in expected.get("doubts", []):
        score.doubts_expected += 1
        tx = matched.get(doubt["transaction_id"])
        if tx and any(d.field == doubt["field"] for d in tx.doubts):
            score.doubts_found += 1
        else:
            score.problems.append(f"thiếu nghi ngờ: {doubt['transaction_id']}.{doubt['field']} ({doubt['reason']})")

    read_contacts = {(c.kind.value, c.value.value) for c in reading.contacts}
    expected_contacts = {(c["kind"], c["value"]) for c in expected.get("contacts", [])}
    for kind, value in sorted(expected_contacts):
        score.contacts_expected += 1
        if (kind, value) in read_contacts:
            score.contacts_found += 1
        else:
            score.problems.append(f"thiếu liên hệ {kind} {value}")
    for kind, value in sorted(read_contacts - expected_contacts):
        score.problems.append(f"liên hệ thừa {kind} {value}")

    read_images = {img.image_id: img for img in reading.images}
    for img in expected["images"]:
        score.images_expected += 1
        got = read_images.get(img["image_id"])
        readable_ok = got is not None and (
            got.readable in img.get("readable_acceptable", [img["readable"]])
            or (img.get("accept_low_confidence_instead") and not pool)
        )
        doc_type_ok = got is not None and (
            not img["readable"] or not got.readable
            or got.doc_type.value in img.get("doc_type_acceptable", [img["doc_type"]])
        )
        if readable_ok and doc_type_ok:
            score.images_ok += 1
        else:
            score.problems.append(
                f"{img['image_id']}: đọc readable={got.readable if got else None}, "
                f"doc_type={got.doc_type.value if got else None}; đúng {img['readable']}, {img['doc_type']}"
            )

    txs, _ = to_case_records(reading)
    score.loss_expected = expected["totals"]["net_loss"]
    score.loss_read = compute_damage(merge_transactions(txs), confirmed_only=False).net_loss_vnd
    if not score.loss_ok:
        score.problems.append(f"thiệt hại tạm tính {score.loss_read}, đúng {score.loss_expected}")
    return score


def expected_as_reading(expected: dict) -> dict:
    """Dựng câu trả lời hoàn hảo từ đáp án. Chỉ dùng để test bộ chấm, không dùng trong sản phẩm."""
    def f(value):
        return {"value": value, "confidence": "high"}

    transactions = []
    for exp in [*expected["transactions"], *expected.get("unrelated_transactions", [])]:
        transactions.append({
            "appears_in": exp["appears_in"],
            **{k: f(exp.get(k)) for k in ("direction", "amount_vnd", "occurred_at", "transaction_ref", "own_bank",
                                          "counterparty_account", "counterparty_bank", "counterparty_name", "memo", "role")},
            "doubts": [
                {"field": d["field"], "reason": d["reason"]}
                for d in expected.get("doubts", []) if d["transaction_id"] == exp["id"]
            ],
        })
    return {
        "images": [{"image_id": i["image_id"], "doc_type": i["doc_type"], "readable": i["readable"]} for i in expected["images"]],
        "transactions": transactions,
        "contacts": [{"kind": c["kind"], "value": f(c["value"]), "image_id": c.get("image_id")} for c in expected.get("contacts", [])],
    }
