"""Xuất hợp đồng dữ liệu cho backend (B) và giao diện (C).

Chạy từ thư mục agent:  .venv\\Scripts\\python contract\\export.py
Sinh ra:
- contract/schemas/*.json: JSON Schema của từng kiểu (C sinh kiểu TypeScript từ đây)
- contract/examples/*.json: dữ liệu mẫu ca chị Lan, chạy thật qua code (không viết tay)
"""

import hashlib
import json
import sys
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from giovang_agent import schemas as s
from giovang_agent.evals.reader_eval import expected_as_reading, load_case
from giovang_agent.tools import (
    build_documents,
    build_plan,
    build_timeline,
    case_urgency,
    compute_damage,
    find_gaps,
    merge_transactions,
    parse_case_reading,
    to_case_records,
)
from giovang_agent.tools.gaps import question_target

ROOT = Path(__file__).parent
AGENT = ROOT.parent

EXPORTED: dict[str, type[BaseModel] | object] = {
    "CaseState": s.CaseState,
    "Victim": s.Victim,
    "Transaction": s.Transaction,
    "Evidence": s.Evidence,
    "Question": s.Question,
    "PlanItem": s.PlanItem,
    "CaseEvent": s.CaseEvent,
    "AgentResult": s.AgentResult,
    "AgentEvent": s.AgentEvent,
    "DamageSummary": s.DamageSummary,
    "Timeline": s.Timeline,
    "CaseDocuments": s.CaseDocuments,
    "ScamVerdict": s.ScamVerdict,
    "Cluster": s.Cluster,
    "ClusterSummary": s.ClusterSummary,
    "UrgencyScore": s.UrgencyScore,
}


def export_schemas() -> None:
    out = ROOT / "schemas"
    out.mkdir(exist_ok=True)
    for name, kind in EXPORTED.items():
        schema = kind.model_json_schema() if isinstance(kind, type) else TypeAdapter(kind).json_schema()
        (out / f"{name}.json").write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")


def _dump(obj) -> object:
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, list):
        return [_dump(o) for o in obj]
    return obj


def _confirm_all(tx: s.Transaction) -> s.Transaction:
    updates = {name: getattr(tx, name).model_copy(update={"confirmed": True}) for name in s.EXTRACTED_TX_FIELDS}
    return tx.model_copy(update=updates)


# Mã giao dịch của khoản 5 triệu không có trên ảnh nào: người dùng gõ vào sau khi agent hỏi.
USER_TYPED_REF = "FT26333144803"


def _user_answers_missing_ref(tx: s.Transaction) -> s.Transaction:
    # Chỉ khoản 5 triệu bị cắt mã (agent hỏi đúng khoản này); khoản nhận lại và dòng sao kê giữ nguyên.
    if tx.transaction_ref.value is not None or tx.direction.value != s.Direction.OUT or tx.amount_vnd.value != 5_000_000:
        return tx
    typed = s.Extracted[s.TransactionRef](value=USER_TYPED_REF, confidence="high", source_image_id=None, edited_by_user=True)
    return tx.model_copy(update={"transaction_ref": typed})


def export_examples() -> None:
    out = ROOT / "examples"
    out.mkdir(exist_ok=True)
    case_dir = AGENT / "eval" / "images" / "lan"
    images, expected = load_case(case_dir)
    ids = iter(f"tx-{i}" for i in range(1, 100))
    parsed = parse_case_reading(expected_as_reading(expected), image_ids=[i.image_id for i in images])
    txs, contacts = to_case_records(parsed.reading, new_id=lambda: next(ids))
    txs = merge_transactions(txs)

    now = s.VN_TZ and __import__("datetime").datetime(2026, 11, 29, 15, 0, tzinfo=s.VN_TZ)
    doc_types = {img.image_id: img.doc_type for img in parsed.reading.images}
    evidence = [
        s.Evidence(
            id=img.image_id, kind="image", sha256=hashlib.sha256(img.data).hexdigest(), mime="image/png",
            size_bytes=len(img.data), read_status="ok", doc_type=doc_types.get(img.image_id),
            transaction_ids=[tx.id for tx in txs if img.image_id in tx.source_image_ids],
            contacts=[c for c in contacts if c.value.source_image_id == img.image_id],
        )
        for img in images
    ]
    gaps = find_gaps(txs, evidence, now=now)
    first = gaps[0]
    question = s.Question(
        id="q-1", gap_code=first.code, **question_target(first),
        text="Ảnh chuyển 5.000.000đ lúc 14:48 bị cắt mất mã giao dịch. Bạn chụp lại phần dưới hoặc gõ mã giúp mình nhé?",
        reason="Ngân hàng cần mã giao dịch để tra soát.", asked_at=now,
    )
    victim = s.Victim(
        full_name="NGUYEN THI LAN", date_of_birth="1968-04-12", id_number="079123456789", id_issued_on="2021-07-20",
        id_issued_by="Cục Cảnh sát QLHC về TTXH", phone="0912345678", address="Phường Võ Thị Sáu, TP. Hồ Chí Minh",
        own_accounts=[{"bank": "VCB", "account_number": "1012345678"}],
    )
    filing = s.Filing(police_unit="Công an phường Võ Thị Sáu, TP. Hồ Chí Minh", place="TP. Hồ Chí Minh")
    reading_state = s.CaseState(
        case_id="case-lan", created_at=now, consent_at=now, victim=victim, filing=filing, status="needs_input",
        evidence=evidence, transactions=txs, questions=[question], plan=build_plan(txs, now=now), model_calls=2,
    )
    confirmed = [_confirm_all(_user_answers_missing_ref(tx)) for tx in txs]
    confirmed_state = reading_state.model_copy(update={
        "status": s.CaseStatus.READY, "transactions": confirmed, "plan": build_plan(confirmed, now=now, previous=reading_state.plan),
        "questions": [question.model_copy(update={"answered": True})],
    })
    result = s.AgentResult(
        state=reading_state,
        events=[
            s.AgentEvent(at=now, kind="step", message="Đang đọc 6 ảnh"),
            s.AgentEvent(at=now, kind="tool_result", tool="read_case", message="Tìm thấy 4 giao dịch và 2 dòng không liên quan"),
            s.AgentEvent(at=now, kind="question", message="Hỏi 1 câu: mã giao dịch bị cắt"),
        ],
        new_questions=[question],
    )
    examples = {
        "case_after_reading": reading_state,
        "case_after_confirmation": confirmed_state,
        "agent_result_after_upload": result,
        "events": [s.EvidenceUploaded(evidence_ids=[i.image_id for i in images]), s.NarrativeSubmitted(),
                   s.QuestionAnswered(question_id="q-1"), s.FieldsConfirmed(transaction_ids=[t.id for t in txs]),
                   s.PlanItemToggled(item_id="stop_transfers", done=True)],
        "damage_official": compute_damage(confirmed),
        "damage_preview_before_confirmation": compute_damage(txs, confirmed_only=False),
        "timeline": build_timeline(confirmed),
        "urgency": case_urgency(reading_state, now=now, linked_case_count=2),
        "documents": build_documents(confirmed_state, now=now),
    }
    for name, obj in examples.items():
        (out / f"{name}.json").write_text(json.dumps(_dump(obj), ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    export_schemas()
    export_examples()
    print(f"Đã xuất {len(EXPORTED)} schema và dữ liệu mẫu vào {ROOT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
