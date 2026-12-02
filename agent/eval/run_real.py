"""Đo bộ đọc trên ảnh chụp màn hình THẬT của nhóm. GỌI MODEL THẬT (dưới 0,005 USD mỗi ca).

    .venv\\Scripts\\python eval\\run_real.py

Ảnh thật nằm trong `eval/images/real/` (bị gitignore, KHÔNG commit, KHÔNG đưa vào bài nộp).
Mỗi ca là một thư mục: các ảnh (png/jpg) và `answers.json` ghi đáp án, ví dụ:

    {
      "transactions": [
        {"direction": "out", "amount_vnd": 150000, "time": "2026-11-30 09:12", "ref": "FT26334012345"},
        {"direction": "in", "amount_vnd": 2000000, "time": "2026-11-28 18:40", "ref": null}
      ]
    }

- Chỉ ghi giao dịch nhìn thấy được trên ảnh. Một lần chuyển xuất hiện trên hai ảnh thì ghi một lần.
- `time` theo giờ trên ảnh; bỏ trống (null) nếu ảnh không có giờ. `ref` là mã giao dịch, null nếu không có.
- Che tên và số tài khoản trước khi chụp: bộ chấm không chấm hai trường này.
"""

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from giovang_agent.config import load_env, model_for

load_env()

from giovang_agent.llm import Budget, LLMError, default_client  # noqa: E402
from giovang_agent.reader import CaseImage, read_case  # noqa: E402
from giovang_agent.schemas import VN_TZ  # noqa: E402

ROOT = Path(__file__).parent / "images" / "real"
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
TIME_TOLERANCE = timedelta(minutes=2)


def _norm_ref(ref):
    return "".join(ch for ch in str(ref).upper() if ch.isalnum()) if ref else None


def score(read, answers) -> dict:
    pool = [tx for tx in read.transactions if tx.amount_vnd.value is not None]
    result = {"expected": len(answers), "found": 0, "time_ok": 0, "time_checked": 0, "ref_ok": 0, "ref_checked": 0,
              "problems": []}
    for exp in answers:
        match = next((tx for tx in pool if tx.amount_vnd.value == exp["amount_vnd"]
                      and tx.direction.value == exp["direction"]), None)
        label = f"{exp['direction']} {exp['amount_vnd']:,}"
        if match is None:
            result["problems"].append(f"thiếu {label}")
            continue
        pool.remove(match)
        result["found"] += 1
        if exp.get("time"):
            result["time_checked"] += 1
            want = datetime.strptime(exp["time"], "%Y-%m-%d %H:%M").replace(tzinfo=VN_TZ)
            got = match.occurred_at.value
            if got is not None and abs(got - want) <= TIME_TOLERANCE:
                result["time_ok"] += 1
            else:
                result["problems"].append(f"{label}: giờ đọc {got}, đúng {exp['time']}")
        if "ref" in exp:
            result["ref_checked"] += 1
            if _norm_ref(match.transaction_ref.value) == _norm_ref(exp["ref"]):
                result["ref_ok"] += 1
            else:
                result["problems"].append(f"{label}: mã đọc {match.transaction_ref.value}, đúng {exp['ref']}")
    result["extra"] = len(pool)
    result["problems"] += [f"thừa {tx.direction.value} {tx.amount_vnd.value:,}" for tx in pool]
    return result


def main() -> int:
    cases = sorted(p for p in ROOT.iterdir() if p.is_dir() and (p / "answers.json").exists()) if ROOT.exists() else []
    if not cases:
        print(f"Chưa có ca nào trong {ROOT}. Xem hướng dẫn ở đầu file này.")
        return 1
    client = default_client()
    log = Path(__file__).parent / "results" / f"real-usage-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    log.parent.mkdir(exist_ok=True)
    budget = Budget(daily_usd=0.10, max_calls_per_case=10, log_path=log)
    totals = {"expected": 0, "found": 0, "extra": 0, "time_ok": 0, "time_checked": 0, "ref_ok": 0, "ref_checked": 0}
    for case in cases:
        files = sorted(f for f in case.iterdir() if f.suffix.lower() in MIME)
        images = [CaseImage(image_id=f"img-{i + 1}", data=f.read_bytes(), mime=MIME[f.suffix.lower()])
                  for i, f in enumerate(files)]
        answers = json.loads((case / "answers.json").read_text(encoding="utf-8"))["transactions"]
        started = time.perf_counter()
        try:
            read = read_case(client, images, model=model_for("reader"),
                             case_id=f"real-{case.name}"[:40], budget=budget, now=datetime.now(VN_TZ))
        except LLMError as exc:
            print(f"{case.name}: LỖI {type(exc).__name__}: {exc}")
            continue
        r = score(read.reading, answers)
        for k in totals:
            totals[k] += r[k]
        print(f"{case.name} ({len(images)} ảnh, {time.perf_counter() - started:.1f}s): giao dịch {r['found']}/{r['expected']}, "
              f"thừa {r['extra']}, giờ {r['time_ok']}/{r['time_checked']}, mã {r['ref_ok']}/{r['ref_checked']}")
        for p in r["problems"]:
            print(f"    - {p}")
        for w in read.warnings:
            print(f"    cảnh báo: {w}")
    print(f"\nTổng: giao dịch {totals['found']}/{totals['expected']}, thừa {totals['extra']}, "
          f"giờ {totals['time_ok']}/{totals['time_checked']}, mã {totals['ref_ok']}/{totals['ref_checked']}; "
          f"{budget.spent_today():.4f} USD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
