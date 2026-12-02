"""Chạy agent trọn vụ trên nhiều ca ảnh và kiểm tự động. GỌI MODEL THẬT (khoảng 0,005-0,02 USD mỗi ca).

    .venv\\Scripts\\python eval\\run_agent_cases.py [--cases holdout/h1 ...]

Mỗi ca: tải ảnh -> agent hỏi và lập kế hoạch -> người dùng bỏ qua mọi câu hỏi -> xác nhận -> hồ sơ.
Kiểm: không lỗi model, câu hỏi chỉ trỏ tới giao dịch có thật, không quá 2 câu một lượt, không sai chính tả,
kế hoạch có đủ việc bắt buộc, thiệt hại chính thức đúng đáp án, tường trình do model viết và qua lớp chặn.
"""

import argparse
import json
import re
import sys
import time
from datetime import timedelta
from pathlib import Path

from giovang_agent.config import load_env

load_env()

from giovang_agent.evals.reader_eval import load_case  # noqa: E402
from giovang_agent.llm import Budget, default_client  # noqa: E402
from giovang_agent.orchestrator import advance, prepare_documents  # noqa: E402
from giovang_agent.policy import spelling_errors  # noqa: E402
from giovang_agent.schemas import EXTRACTED_TX_FIELDS, AgentEventKind, CaseState, Evidence, Victim  # noqa: E402
from giovang_agent.tools import compute_damage  # noqa: E402
from giovang_agent.tools.plan import CORE_TASKS  # noqa: E402

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from run_reader import CASE_CLOCK  # noqa: E402

DEFAULT = [f"holdout/h{i}" for i in range(1, 6)] + ["lan"]


ENGLISH = re.compile(r"\b(task|unclear|role|scam|transfer|bait|unrelated|gap|enum|confirmed|reference)\b", re.IGNORECASE)


def readability(text, where, *, max_words):
    """Kiểm dễ đọc cho người dùng: không quá dài, không lộ chữ kỹ thuật tiếng Anh."""
    problems = []
    words = len(text.split())
    if words > max_words:
        problems.append(f"{where} dài {words} chữ (tối đa {max_words})")
    if ENGLISH.search(text):
        problems.append(f"{where} có chữ kỹ thuật: {ENGLISH.search(text).group(0)}")
    return problems


def confirm_all(state):
    txs = [tx.model_copy(update={n: getattr(tx, n).model_copy(update={"confirmed": True}) for n in EXTRACTED_TX_FIELDS})
           for tx in state.transactions]
    return state.model_copy(update={"transactions": txs})


def run_case(name, client, budget):
    images, expected = load_case(ROOT / "images" / name)
    now = CASE_CLOCK
    state = CaseState(case_id=f"agent-{name.replace('/', '-')}-{int(time.time()) % 100000}", created_at=now,
                      consent_at=now, victim=Victim(full_name="Nguyen Van Thu"),
                      evidence=[Evidence(id=i.image_id, kind="image", sha256=f"{n:064x}", mime=i.mime,
                                         size_bytes=len(i.data)) for n, i in enumerate(images)])
    problems, started = [], time.perf_counter()
    result = advance(state, {"type": "evidence_uploaded", "evidence_ids": [i.image_id for i in images]}, now=now,
                     client=client, images=images, budget=budget)
    state = result.state
    errors = [e.message for e in result.events if e.kind in (AgentEventKind.ERROR, AgentEventKind.WARNING)]
    problems += [f"sự kiện: {m}" for m in errors]
    ids = {tx.id for tx in state.transactions}
    if len(result.new_questions) > 2:
        problems.append(f"{len(result.new_questions)} câu hỏi trong một lượt")
    for q in result.new_questions:
        if not set(q.transaction_ids) <= ids:
            problems.append(f"{q.id} trỏ tới giao dịch không có")
        bad = spelling_errors(q.text + " " + q.reason)
        if bad:
            problems.append(f"{q.id} sai chính tả {bad}")
    for q in result.new_questions:
        problems += readability(q.text, f"{q.id}", max_words=40)
        if q.field == "role" and re.search(r"\b(gõ|ảnh|tải)\b", q.text, re.IGNORECASE):
            problems.append(f"{q.id} câu hỏi có/không mà bảo gõ hoặc gửi ảnh")
    missing_core = {t.code for t in CORE_TASKS} - {p.code for p in state.plan}
    if missing_core:
        problems.append(f"thiếu việc bắt buộc {sorted(missing_core)}")
    extra_items = [p for p in state.plan if p.source == "model"]
    if len(extra_items) > 3:
        problems.append(f"{len(extra_items)} việc do AI thêm (tối đa 3)")
    for p in extra_items:
        if spelling_errors(p.title + " " + p.detail):
            problems.append(f"việc {p.code} sai chính tả")
        problems += readability(p.title, f"tiêu đề {p.code}", max_words=10)
        problems += readability(p.detail, f"chi tiết {p.code}", max_words=35)

    questions = list(result.new_questions)
    while pending := [q for q in state.questions if not q.answered and not q.skipped]:
        now += timedelta(minutes=1)
        r = advance(state, {"type": "question_answered", "question_id": pending[0].id, "skipped": True}, now=now,
                    client=client, budget=budget)
        state = r.state
        questions += r.new_questions
        problems += [f"sự kiện: {e.message}" for e in r.events if e.kind == AgentEventKind.ERROR]
    state = confirm_all(state)
    docs, warnings = prepare_documents(state, now=now, client=client, budget=budget)
    problems += [f"hồ sơ: {w}" for w in warnings]
    want = expected["totals"]["net_loss"]
    got = compute_damage(state.transactions, confirmed_only=True).net_loss_vnd
    if got != want:
        problems.append(f"thiệt hại {got:,} khác đáp án {want:,}")
    if docs.statement.source != "model" and want:
        problems.append("tường trình rơi về mẫu")

    print(f"\n=== {name}: {len(state.transactions)} giao dịch, thiệt hại {got:,}đ, {len(questions)} câu hỏi, "
          f"{len(extra_items)} việc do model thêm, {state.model_calls} lần gọi, {time.perf_counter() - started:.0f}s")
    for q in questions:
        print(f"  HỎI [{q.field}] {q.text}")
    for p in extra_items:
        print(f"  VIỆC [{p.priority}] {p.title}: {p.detail}")
    if docs.statement.source == "model":
        story = docs.statement.paragraphs[1:-3] if len(docs.statement.paragraphs) > 4 else docs.statement.paragraphs
        for para in story:
            print(f"  | {para}")
    print("  KIỂM: " + ("đạt" if not problems else "; ".join(problems)))
    return not problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", nargs="+", default=DEFAULT)
    parser.add_argument("--max-usd", type=float, default=0.20)
    args = parser.parse_args()
    log = ROOT / "results" / f"agent-usage-{int(time.time())}.jsonl"
    log.parent.mkdir(exist_ok=True)
    budget = Budget(daily_usd=args.max_usd, max_calls_per_case=40, log_path=log)
    client = default_client()
    results = {name: run_case(name, client, budget) for name in args.cases}
    passed = sum(results.values())
    print(f"\nĐạt {passed}/{len(args.cases)} ca; {budget.spent_today():.4f} USD")
    out = ROOT / "results" / f"agent-cases-{int(time.time())}.json"
    out.write_text(json.dumps({"passed": passed, "total": len(results), "cases": results,
                               "usd": budget.spent_today()}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Kết quả: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
