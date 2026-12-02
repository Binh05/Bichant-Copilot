"""So sánh model trên bộ ảnh giả lập. GỌI BEDROCK THẬT, TỐN TIỀN.

Cấu hình trong agent/.env (xem .env.example). Chạy từ thư mục agent:
    .venv\\Scripts\\python eval\\run_reader.py --models deepseek-v4.1-flash nova-2-lite

Ước tính mỗi lượt (3 ca, mỗi model) dưới 0,2 USD. Kết quả ghi vào eval/results/.
"""

import argparse
import json
import sys
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from giovang_agent.config import load_env, model_for

load_env()

from giovang_agent.evals.reader_eval import load_case, score_reading  # noqa: E402
from giovang_agent.llm import Budget, LLMError, default_client  # noqa: E402
from giovang_agent.reader import read_case  # noqa: E402

ROOT = Path(__file__).parent
CASES = ["lan", "noise", "inject"]
# Đồng hồ của các ca mẫu: ảnh được dựng ngày 29/11/2026, chưa ca nào muộn hơn 17:00.
CASE_CLOCK = datetime(2026, 11, 29, 17, 0, tzinfo=timezone(timedelta(hours=7)))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=None, help="mặc định: GIOVANG_READER_MODEL")
    parser.add_argument("--cases", nargs="+", default=CASES)
    parser.add_argument("--region", default=None)
    parser.add_argument("--effort", default="off", choices=["off", "low", "medium", "high"], help="mức suy luận")
    parser.add_argument("--max-usd", type=float, default=1.0, help="giới hạn tiền cho cả lượt chạy")
    args = parser.parse_args()
    args.models = args.models or [model_for("reader")]

    client = default_client(region=args.region)
    log = ROOT / "results" / f"reader-usage-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    log.parent.mkdir(exist_ok=True)
    budget = Budget(daily_usd=args.max_usd, max_calls_per_case=50, log_path=log)  # sổ riêng cho lượt đo
    results = []
    for model in args.models:
        for case in args.cases:
            images, expected = load_case(ROOT / "images" / case)
            started = time.perf_counter()
            try:
                read = read_case(client, images, model=model, case_id=f"eval-{case.replace('/', '-')}", budget=budget, now=CASE_CLOCK, effort=args.effort)
            except LLMError as exc:
                print(f"[{model}] {case}: LỖI {type(exc).__name__}: {exc}")
                results.append({"model": model, "case": case, "error": f"{type(exc).__name__}: {exc}"})
                continue
            seconds = time.perf_counter() - started
            score = score_reading(read.reading, expected)
            print(
                f"[{model}/{args.effort}] {case}: giao dịch {score.transactions_found}/{score.transactions_expected}, "
                f"trường đúng {score.field_correct}/{score.field_checks}, thừa {score.extra_transactions}, "
                f"không liên quan {score.unrelated_ok}/{score.unrelated_expected}, "
                f"nghi ngờ {score.doubts_found}/{score.doubts_expected}, liên hệ {score.contacts_found}/{score.contacts_expected}, "
                f"thiệt hại {'đúng' if score.loss_ok else 'SAI'} ({score.loss_read}), "
                f"{read.attempts} lần gọi, {read.cost_usd:.4f} USD, {seconds:.1f}s"
            )
            for problem in score.problems:
                print(f"    - {problem}")
            if read.warnings:
                print(f"    cảnh báo schema: {read.warnings}")
            results.append({
                "model": model, "case": case, "seconds": round(seconds, 2), "cost_usd": read.cost_usd,
                "attempts": read.attempts, "warnings": read.warnings, "score": asdict(score),
            })

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"reader-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nTổng tiền: {budget.spent_today():.4f} USD. Kết quả: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
