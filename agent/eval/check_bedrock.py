"""Kiểm tra tài khoản AWS dùng được Bedrock: liệt kê model id và inference profile phù hợp.

Không tốn tiền khi chỉ liệt kê. Thêm --ping <bí danh> để gửi một câu rất ngắn (vài token).

Cấu hình trong agent/.env (xem .env.example). Chạy từ thư mục agent:
    .venv\\Scripts\\python eval\\check_bedrock.py
    .venv\\Scripts\\python eval\\check_bedrock.py --ping claude-sonnet-5.5 gpt-6.1-terra
"""

import argparse
import os
import sys

from giovang_agent.config import load_env

load_env()  # phải chạy trước khi boto3 đọc credentials

import boto3  # noqa: E402

from giovang_agent.llm import BedrockClient, Budget, LLMError, content, get_model, metered_converse  # noqa: E402
from giovang_agent.llm.structured import build_request

KEYWORDS = ("sonnet", "haiku", "opus", "terra", "nova")


def list_models(region: str | None) -> None:
    bedrock = boto3.client("bedrock", region_name=region)
    print("Model nền tảng:")
    for m in bedrock.list_foundation_models(byOutputModality="TEXT")["modelSummaries"]:
        if any(k in m["modelId"].lower() for k in KEYWORDS):
            print(f"  {m['modelId']:<55} ảnh={'IMAGE' in m.get('inputModalities', [])}  {m.get('modelLifecycle', {}).get('status', '')}")
    print("Inference profile:")
    try:
        for p in bedrock.list_inference_profiles(maxResults=1000)["inferenceProfileSummaries"]:
            if any(k in p["inferenceProfileId"].lower() for k in KEYWORDS):
                print(f"  {p['inferenceProfileId']}")
    except Exception as exc:  # một số tài khoản không có quyền liệt kê
        print(f"  không liệt kê được: {exc}")


def ping(alias: str, region: str | None) -> int:
    spec = get_model(alias)
    print(f"{alias}: {spec.model_id_env} = {os.environ.get(spec.model_id_env, '(chưa đặt)')}")
    request = build_request(spec, system="Answer with one word.", messages=[content.user("Say OK.")], max_tokens=10)
    try:
        response, record = metered_converse(
            BedrockClient(region=region), request, spec=spec, case_id="ping", purpose="ping", budget=Budget(daily_usd=0.05)
        )
    except LLMError as exc:
        print(f"  LỖI {type(exc).__name__}: {exc}")
        return 1
    print(f"  trả lời: {response.text!r}, {record.cost_usd:.6f} USD, {response.latency_ms} ms")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default=os.environ.get("AWS_REGION"))
    parser.add_argument("--ping", nargs="*", default=[])
    args = parser.parse_args()
    print("Tài khoản:", boto3.client("sts", region_name=args.region).get_caller_identity()["Account"], "region", args.region)
    list_models(args.region)
    return max([ping(alias, args.region) for alias in args.ping], default=0)


if __name__ == "__main__":
    sys.exit(main())
