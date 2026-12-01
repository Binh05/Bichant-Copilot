"""Đo luật lừa lần hai trên bộ tin nhắn `messages.jsonl`.

Chạy: .venv\\Scripts\\python eval\\run_rules.py

Bộ tin nhắn do nhóm tự viết, chưa phải dữ liệu thật. Con số chỉ cho biết luật có giữ
đúng các ca đã biết hay không, không phải độ chính xác ngoài thực tế.
"""

import json
import sys
from collections import Counter
from pathlib import Path

from giovang_agent.tools import evaluate_rules

DATA = Path(__file__).with_name("messages.jsonl")


def load() -> list[dict]:
    with DATA.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main() -> int:
    rows = load()
    confusion: Counter[tuple[str, str]] = Counter()
    mismatches = []
    for row in rows:
        got = evaluate_rules(row["text"]).risk.value
        confusion[(row["expected"], got)] += 1
        if got != row["expected"]:
            mismatches.append((row["expected"], got, row["text"]))

    levels = ["high", "medium", "low"]
    print(f"{len(rows)} tin nhắn. Hàng: mong đợi, cột: kết quả")
    print("         " + "".join(f"{lv:>8}" for lv in levels))
    for exp in levels:
        print(f"{exp:>8} " + "".join(f"{confusion[(exp, got)]:>8}" for got in levels))

    scams = [r for r in rows if r["expected"] == "high"]
    benign = [r for r in rows if r["expected"] == "low"]
    caught = confusion[("high", "high")]
    false_high = confusion[("low", "high")] + confusion[("medium", "high")]
    print(f"\nBắt đúng tin lừa (HIGH): {caught}/{len(scams)}")
    print(f"Tin bình thường bị gắn HIGH: {confusion[('low', 'high')]}/{len(benign)}")
    print(f"Tổng số lần gắn HIGH nhầm: {false_high}")

    for exp, got, text in mismatches:
        print(f"  lệch: mong {exp}, ra {got}: {text!r}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
