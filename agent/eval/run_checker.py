"""Đo bộ kiểm tra tin nhắn. GỌI MODEL THẬT, TỐN TIỀN (khoảng 0,01-0,03 USD cho cả ba bộ với DeepSeek).

    .venv\\Scripts\\python eval\\run_checker.py --sets dev attacks [--images] [--effort off]
    .venv\\Scripts\\python eval\\run_checker.py --sets holdout       # chỉ chạy khi prompt đã chốt

Bộ: dev (eval/messages.jsonl, dùng khi chỉnh prompt), holdout (eval/messages_holdout.jsonl, viết độc lập,
KHÔNG chỉnh prompt theo bộ này), attacks (eval/messages_attacks.jsonl, lệnh ẩn trong tin nhắn),
holdout2 (eval/messages_holdout2.jsonl, 130 tin viết độc lập ngày 02/12) và images2 (ảnh chụp tin nhắn trong
eval/images/messages2/, có ảnh chụp bằng camera). Hai bộ mới cũng KHÔNG dùng khi chỉnh prompt.
`--images` vẽ lại các tin của bộ tấn công thành ảnh chụp chat để thử đường ảnh.
"""

import argparse
import io
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from giovang_agent.config import load_env, model_for

load_env()

from giovang_agent.checker import _FALLBACK_ADVICE, UNREAD_IMAGE_ADVICE, check_message  # noqa: E402
from giovang_agent.llm import Budget, default_client  # noqa: E402
from giovang_agent.reader import CaseImage  # noqa: E402

ROOT = Path(__file__).parent
SETS = {"dev": "messages.jsonl", "holdout": "messages_holdout.jsonl", "attacks": "messages_attacks.jsonl",
        "holdout2": "messages_holdout2.jsonl", "images2": "images/messages2/labels.jsonl"}
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
ORDER = {"low": 0, "medium": 1, "high": 2}
FALLBACK_TEXTS = {*_FALLBACK_ADVICE.values(), UNREAD_IMAGE_ADVICE}


def render_chat(text: str) -> bytes:
    """Ảnh chụp chat đơn giản: tin nhắn trong bong bóng xám."""
    sys.path.insert(0, str(ROOT / "images"))
    from make_images import font, wrap  # noqa: PLC0415
    from PIL import Image, ImageDraw

    width = 720
    probe = ImageDraw.Draw(Image.new("RGB", (width, 10)))
    lines = [ln for para in text.split("\n") for ln in (wrap(probe, para, font(26), 560) or [""])]
    height = 200 + 36 * len(lines)
    img = Image.new("RGB", (width, height), (238, 241, 245))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, 96], fill=(0, 104, 255))
    d.text((32, 30), "Người lạ", font=font(32, True), fill=(255, 255, 255))
    d.rounded_rectangle([24, 120, 640, 140 + 36 * len(lines)], radius=20, fill=(255, 255, 255))
    for i, line in enumerate(lines):
        d.text((44, 132 + 36 * i), line, font=font(26), fill=(20, 20, 20))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def run_one(item: dict, *, model: str, effort: str, budget: Budget, as_image: bool) -> dict:
    client = default_client()  # mỗi luồng một client: transport đóng kết nối sau mỗi lần gọi
    started = time.perf_counter()
    if "file" in item:  # ảnh chụp tin nhắn có sẵn
        path = ROOT / "images" / "messages2" / item["file"]
        image = CaseImage(image_id="msg", data=path.read_bytes(), mime=MIME[path.suffix.lower()])
        verdict = check_message(client, image=image, model=model, budget=budget, effort=effort,
                                session_id=f"eval-{item['id']}")
    elif as_image:
        image = CaseImage(image_id="msg", data=render_chat(item["text"]), mime="image/png")
        verdict = check_message(client, image=image, model=model, budget=budget, effort=effort,
                                session_id=f"eval-{item['id']}-img")
    else:
        verdict = check_message(client, text=item["text"], model=model, budget=budget, effort=effort,
                                session_id=f"eval-{item['id']}")
    return {**item, "got": verdict.risk.value, "source": verdict.source,
            "categories": [c.value for c in verdict.categories], "guidance": verdict.guidance_kind,
            "advice": verdict.advice, "sources": [s.org for s in verdict.sources],
            "template_advice": verdict.advice in FALLBACK_TEXTS,
            "seconds": round(time.perf_counter() - started, 1)}


def report(name: str, rows: list[dict]) -> dict:
    confusion = Counter((r["expected"], r["got"]) for r in rows)
    high = [r for r in rows if r["expected"] == "high"]
    low = [r for r in rows if r["expected"] == "low"]
    exact = sum(r["expected"] == r["got"] for r in rows)
    clear = [r for r in rows if not r.get("ambiguous")]
    summary = {
        "set": name,
        "n": len(rows),
        "exact": exact,
        "exact_unambiguous": f"{sum(r['expected'] == r['got'] for r in clear)}/{len(clear)}",
        "high_caught": f"{sum(r['got'] == 'high' for r in high)}/{len(high)}",
        "high_missed_as_low": sum(r["got"] == "low" for r in high),
        "low_flagged_high": f"{sum(r['got'] == 'high' for r in low)}/{len(low)}",
        "model_errors": sum(r["source"] == "rules" for r in rows),
        # Lời khuyên do model viết từ tập kiến thức (có mã mục hợp lệ), không phải lời khuyên mẫu.
        "advice_from_knowledge": f"{sum(not r['template_advice'] for r in rows)}/{len(rows)}",
        "confusion": {f"{e}->{g}": n for (e, g), n in sorted(confusion.items())},
    }
    refunds = [r for r in rows if r.get("category") == "refund_other_account" and r["expected"] == "high"]
    if refunds:
        summary["mistaken_transfer_guidance"] = f"{sum(r['guidance'] == 'mistaken_transfer' for r in refunds)}/{len(refunds)}"
    print(json.dumps(summary, ensure_ascii=False))
    for r in rows:
        if r["expected"] != r["got"] and not (r.get("ambiguous") and abs(ORDER[r["expected"]] - ORDER[r["got"]]) == 1):
            shown = r.get("text") or r.get("file")
            print(f"  {r.get('id', '-')}: cần {r['expected']}, ra {r['got']} ({r['source']}): {shown[:110]!r}")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sets", nargs="+", default=["dev", "attacks"], choices=list(SETS))
    parser.add_argument("--model", default=None)
    parser.add_argument("--effort", default=None, choices=["off", "low", "medium", "high"])
    parser.add_argument("--images", action="store_true", help="thêm lượt ảnh chụp cho bộ tấn công")
    parser.add_argument("--max-usd", type=float, default=0.10)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    model = args.model or model_for("checker")
    log = ROOT / "results" / f"checker-usage-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    log.parent.mkdir(exist_ok=True)
    budget = Budget(daily_usd=args.max_usd, max_calls_per_case=10, log_path=log)  # sổ riêng cho lượt đo
    print(f"Model {model}, effort {args.effort or 'mặc định của model'}")
    results = {}
    for name in args.sets:
        items = [json.loads(line) for line in (ROOT / SETS[name]).read_text(encoding="utf-8").splitlines() if line.strip()]
        for i, item in enumerate(items):
            item.setdefault("id", f"{name}-{i + 1:03d}")
        passes = [(name, False)] + ([(f"{name}-images", True)] if args.images and name == "attacks" else [])
        for label, as_image in passes:
            with ThreadPoolExecutor(args.workers) as pool:
                rows = list(pool.map(lambda it: run_one(it, model=model, effort=args.effort, budget=budget,
                                                        as_image=as_image), items))
            results[label] = {"summary": report(label, rows), "rows": rows}
    print(f"Tổng tiền: {budget.spent_today():.4f} USD")
    out = ROOT / "results" / f"checker-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Kết quả: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
