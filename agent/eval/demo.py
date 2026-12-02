"""Chạy trọn ca chị Lan với model thật. GỌI MODEL THẬT, TỐN TIỀN (khoảng 0,01 USD với DeepSeek).

    .venv\\Scripts\\python eval\\demo.py [--case lan] [--effort off] [--max-usd 0.05] [--json out.json]

Các bước giống kịch bản quay video: tải ảnh -> agent hỏi -> người dùng trả lời -> kể lại ->
xác nhận -> hồ sơ. Ở bước trả lời, script đóng vai người dùng: gõ mã giao dịch còn thiếu.
"""

import argparse
import json
import sys
import time
from datetime import timedelta
from pathlib import Path

from giovang_agent.config import load_env, model_for

load_env()

from giovang_agent.evals.reader_eval import load_case  # noqa: E402
from giovang_agent.llm import Budget, default_client  # noqa: E402
from giovang_agent.orchestrator import advance, prepare_documents  # noqa: E402
from giovang_agent.reader import CaseImage  # noqa: E402
from giovang_agent.schemas import EXTRACTED_TX_FIELDS, CaseState, Evidence, Victim  # noqa: E402
from giovang_agent.tools import compute_damage, format_vnd  # noqa: E402

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from run_reader import CASE_CLOCK  # noqa: E402

NARRATIVE = (
    "Chiều nay có người nhắn Telegram mời làm cộng tác viên, làm nhiệm vụ thả tim sản phẩm để nhận hoa hồng. "
    "Lần đầu em chuyển 200 nghìn thì được trả lại 260 nghìn nên em tin. Sau đó họ bảo chuyển tiếp để mở khóa "
    "nhiệm vụ lớn, em chuyển thêm hai lần nữa thì họ đòi nộp phí rút tiền. Em không đưa OTP cho ai, nhưng có cài "
    "một ứng dụng họ gửi link. Họ vẫn đang nhắn em."
)
USER_TYPED_REF = "FT26333144803"


def show(title, result, started):
    print(f"\n=== {title} ({time.perf_counter() - started:.1f}s) ===")
    for e in result.events:
        print(f"  [{e.kind}] {e.message}")
    for q in result.new_questions:
        print(f"  HỎI {q.id}: {q.text}\n        Lý do: {q.reason}")


def confirm_all(state: CaseState) -> CaseState:
    txs = []
    for tx in state.transactions:
        updates = {n: getattr(tx, n).model_copy(update={"confirmed": True}) for n in EXTRACTED_TX_FIELDS}
        txs.append(tx.model_copy(update=updates))
    return state.model_copy(update={"transactions": txs})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", default="lan")
    parser.add_argument("--effort", default="off", choices=["off", "low", "medium", "high"])
    parser.add_argument("--max-usd", type=float, default=0.05)
    parser.add_argument("--json", default=None, help="ghi trạng thái cuối và hồ sơ ra file")
    parser.add_argument("--answer", default="upload", choices=["upload", "type"],
                        help="trả lời câu hỏi mã giao dịch bằng ảnh chụp lại (upload) hay gõ mã (type)")
    args = parser.parse_args()

    images, _ = load_case(ROOT / "images" / args.case)
    client = default_client()
    log = ROOT / "results" / f"demo-usage-{int(time.time())}.jsonl"
    log.parent.mkdir(exist_ok=True)
    budget = Budget(daily_usd=args.max_usd, max_calls_per_case=40, log_path=log)  # sổ riêng cho lượt chạy thử
    now = CASE_CLOCK - timedelta(hours=2)  # 15:00, trong vòng một giờ sau lần chuyển cuối của ca chị Lan
    case_id = f"demo-{args.case.replace('/', '-')}-{int(time.time())}"
    state = CaseState(
        case_id=case_id, created_at=now, consent_at=now,
        victim=Victim(full_name="Nguyen Thi Lan", id_number="001190012345", phone="0912000111"),
        evidence=[Evidence(id=i.image_id, kind="image", sha256=f"{n:064x}", mime=i.mime, size_bytes=len(i.data))
                  for n, i in enumerate(images)],
    )
    common = {"client": client, "budget": budget, "agent_effort": args.effort}
    print(f"Model: đọc {model_for('reader')}, agent {model_for('agent')}, effort {args.effort}")

    t = time.perf_counter()
    result = advance(state, {"type": "evidence_uploaded", "evidence_ids": [i.image_id for i in images]},
                     now=now, images=images, **common)
    show("1. Tải ảnh", result, t)
    state = result.state
    preview = compute_damage(state.transactions, confirmed_only=False)
    print(f"  Thiệt hại tạm tính: {format_vnd(preview.net_loss_vnd)}; trạng thái {state.status}")
    for p in state.plan:
        due = p.due_at.strftime("%H:%M %d/%m") if p.due_at else "-"
        print(f"  KẾ HOẠCH [{p.priority}] {due} {p.title} ({p.source})")

    while pending := [q for q in state.questions if not q.answered and not q.skipped]:
        q = pending[0]
        now += timedelta(minutes=2)
        tx = next(tx for tx in state.transactions if tx.id in q.transaction_ids)
        if q.field == "transaction_ref" and args.answer == "upload" and args.case == "lan":
            data = (ROOT / "images" / "lan_followup" / "img-7.png").read_bytes()
            extra = CaseImage(image_id="img-7", data=data, mime="image/png")
            images = [*images, extra]
            state = state.model_copy(update={"evidence": [*state.evidence, Evidence(
                id="img-7", kind="image", sha256="f" * 64, mime="image/png", size_bytes=len(data))]})
            t = time.perf_counter()
            result = advance(state, {"type": "evidence_uploaded", "evidence_ids": ["img-7"]}, now=now, images=images,
                             **common)
            show(f"2a. Tải ảnh chụp lại cho {q.id}", result, t)
            state = result.state
            loss = compute_damage(state.transactions, confirmed_only=False).net_loss_vnd
            print(f"  Số giao dịch: {len(state.transactions)}; thiệt hại tạm tính {format_vnd(loss)}")
        elif q.field == "transaction_ref":
            tx.transaction_ref = tx.transaction_ref.model_copy(update={
                "value": USER_TYPED_REF, "confirmed": True, "edited_by_user": True, "source_image_id": None})
        t = time.perf_counter()
        result = advance(state, {"type": "question_answered", "question_id": q.id, "skipped": q.field != "transaction_ref"},
                         now=now, **common)
        show(f"2. Trả lời {q.id}", result, t)
        state = result.state

    now += timedelta(minutes=3)
    t = time.perf_counter()
    result = advance(state, {"type": "narrative_submitted"}, now=now, narrative_text=NARRATIVE, **common)
    show("3. Kể lại", result, t)
    state = result.state
    print(f"  Lời kể: {state.narrative.model_dump(mode='json') if state.narrative else None}")
    for p in state.plan:
        due = p.due_at.strftime("%H:%M %d/%m") if p.due_at else "-"
        print(f"  KẾ HOẠCH [{p.priority}] {due} {p.title} — {p.detail} ({p.source})")

    now += timedelta(minutes=5)
    state = confirm_all(state)
    result = advance(state, {"type": "fields_confirmed", "transaction_ids": [tx.id for tx in state.transactions]},
                     now=now, **common)
    state = result.state
    t = time.perf_counter()
    docs, warnings = prepare_documents(state, now=now, client=client, budget=budget)
    print(f"\n=== 4. Hồ sơ ({time.perf_counter() - t:.1f}s) === trạng thái {state.status}, "
          f"thiệt hại chính thức {format_vnd(docs.confirmed_loss_vnd)}, diễn biến: {docs.police_report.narrative.source} {warnings}")
    from giovang_agent.tools import dispute_text, report_text

    for text in [report_text(docs.police_report), *(dispute_text(f) for f in docs.dispute_forms)]:
        print("  | " + text.replace("\n", "\n  | ") + "\n")
    print(f"\nTổng: {state.model_calls} lần gọi model, {budget.spent_today():.4f} USD")
    if args.json:
        Path(args.json).write_text(json.dumps({"state": state.model_dump(mode="json"),
                                               "documents": docs.model_dump(mode="json")}, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
