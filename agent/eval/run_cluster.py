"""Gom cụm 200 vụ giả lập rồi tóm tắt cụm bằng model thật. TỐN TIỀN (dưới 0,01 USD mỗi cụm với DeepSeek).

    .venv\\Scripts\\python eval\\run_cluster.py [--all]

Mặc định chỉ tóm tắt cụm chứa vụ chị Lan (kịch bản giám khảo bước 4). `--all` tóm tắt mọi cụm.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from giovang_agent.config import load_env

load_env()

from giovang_agent.cluster import group_cases, summarize_cluster  # noqa: E402
from giovang_agent.llm import Budget, default_client  # noqa: E402

CASES = Path(__file__).parent / "cases"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--max-usd", type=float, default=0.05)
    args = parser.parse_args()
    cases = [json.loads(line) for line in (CASES / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    gold = json.loads((CASES / "clusters.json").read_text(encoding="utf-8"))
    now = datetime.fromisoformat(gold["now"])
    clusters = group_cases(cases)
    found = sorted(sorted(c.case_id for c in cl.cases) for cl in clusters)
    expected = sorted(sorted(ids) for ids in gold["clusters"].values())
    print(f"{len(cases)} vụ -> {len(clusters)} cụm; khớp đáp án: {found == expected}")
    if not args.all:
        clusters = [cl for cl in clusters if any(c.case_id == "case-lan" for c in cl.cases)]
    log = Path(__file__).parent / "results" / f"cluster-usage-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    log.parent.mkdir(exist_ok=True)
    client, budget = default_client(), Budget(daily_usd=args.max_usd, log_path=log)  # sổ riêng cho lượt đo
    for cl in clusters:
        summary, warnings = summarize_cluster(client, cl, now=now, budget=budget)
        f = summary.facts
        print(f"\n=== {cl.cluster_id}: {f.case_count} vụ, {f.total_loss_vnd:,}đ, {f.cases_in_golden_window} vụ trong giờ vàng"
              f" ({summary.source} {warnings})")
        for p in summary.summary:
            print("  | " + p)
        for r in summary.requests:
            print(f"  ĐỀ NGHỊ -> {r.to_bank}: {[i.value for i in r.identifiers]}")
            for p in r.paragraphs:
                print("    | " + p)
    print(f"\nTổng tiền: {budget.spent_today():.4f} USD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
