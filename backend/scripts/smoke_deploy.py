import json
import sys
import time
from pathlib import Path
from secrets import token_hex
from urllib.parse import urljoin

import httpx

REPO = Path(__file__).resolve().parents[2]
LAN = REPO / "agent" / "eval" / "images" / "lan"
FOLLOWUP = REPO / "agent" / "eval" / "images" / "lan_followup" / "img-7.png"
EXPECTED_LOSS = 6_440_000
STORY = (
    "Có người nhắn Zalo mời làm nhiệm vụ online, nói nạp tiền làm nhiệm vụ sẽ được hoàn tiền kèm hoa hồng. "
    "Lần đầu tôi được trả lại 260 nghìn nên tin, sau đó chuyển thêm hai lần thì họ không trả nữa. "
    "Họ vẫn đang nhắn đòi tôi nạp tiếp để rút tiền."
)
MESSAGES = (
    ("Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé", {"medium", "high"}, True),
    ("Chị cần nộp 12 triệu để rút tiền về tài khoản", {"high"}, False),
    ("Bên em chuyên hỗ trợ lấy lại tiền bị lừa, phí 10% sau khi thu hồi", {"high"}, False),
    ("Chiều nay đi ăn không?", {"low"}, False),
)


class Check:
    def __init__(self) -> None:
        self.failed = 0

    def report(self, ok: bool, name: str, detail: str = "") -> bool:
        if not ok:
            self.failed += 1
        print(f"[{'ĐẠT' if ok else 'KHÔNG ĐẠT'}] {name}" + (f": {detail}" if detail else ""), flush=True)
        return ok


class Api:
    def __init__(self, origin: str) -> None:
        self.origin = origin.rstrip("/")
        self.http = httpx.Client(timeout=httpx.Timeout(300.0, connect=15.0), follow_redirects=False)

    def call(self, method: str, path: str, *, status: int = 200, token: str | None = None,
             idempotent: bool = False, if_match: int | None = None, **kwargs) -> dict:
        headers = dict(kwargs.pop("headers", {}))
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if idempotent:
            headers["Idempotency-Key"] = token_hex(12)
        if if_match is not None:
            headers["If-Match"] = f'"{if_match}"'
        response = self.http.request(method, f"{self.origin}/api/v1{path}", headers=headers, **kwargs)
        try:
            body = response.json()
        except ValueError as exc:
            raise RuntimeError(f"{method} {path}: {response.status_code}, không phải JSON") from exc
        if response.status_code != status or not body.get("success"):
            error = body.get("error") or {}
            raise RuntimeError(f"{method} {path}: {response.status_code} {error.get('code')} "
                               f"{json.dumps(error.get('details', []), ensure_ascii=False)[:300]}")
        return body["data"]

    def download(self, url: str) -> bytes:
        response = self.http.get(urljoin(self.origin + "/", url))
        return response.content if response.status_code == 200 else b""


def expected_by_amount() -> dict[int, dict]:
    data = json.loads((LAN / "expected.json").read_text(encoding="utf-8"))
    return {tx["amount_vnd"]: tx for tx in data["transactions"]}


def answer_value(target: str, expected: dict):
    if target == "transaction_code":
        return expected.get("transaction_ref")
    if target == "bank_name":
        return expected.get("own_bank")
    if target == "counterparty_account":
        if expected.get("counterparty_account") and expected.get("counterparty_bank"):
            return {"account_number": expected["counterparty_account"], "bank_code": expected["counterparty_bank"]}
        return None
    if target == "amount_vnd":
        return expected["amount_vnd"]
    if target == "occurred_at":
        return expected["occurred_at"]
    if target == "direction":
        return "outgoing" if expected["direction"] == "out" else "incoming"
    if target == "role":
        return True
    return None


def check_public(api: Api, check: Check) -> None:
    try:
        api.http.get(f"{api.origin}/health/ready").raise_for_status()
        check.report(True, "Backend sẵn sàng, kết nối được DB")
    except httpx.HTTPError as exc:
        check.report(False, "Backend sẵn sàng, kết nối được DB", str(exc))
        raise SystemExit(1) from exc
    items = api.call("GET", "/emergency-checklist")["items"]
    check.report(len(items) == 4 and all(item.get("sources") for item in items),
                 "Checklist khẩn cấp có 4 việc, việc nào cũng có nguồn", f"{len(items)} việc")
    wrong = api.call("GET", "/emergency-checklist", params={"scenario": "wrong_transfer"})["items"]
    check.report(bool(wrong), "Checklist chuyển nhầm", f"{len(wrong)} bước")
    for text, risks, needs_guidance in MESSAGES:
        started = time.perf_counter()
        result = api.call("POST", "/scam-checks/message", json={"content": text})
        seconds = time.perf_counter() - started
        ok = (result["checked_by"] == "ai" and result["risk_level"] in risks
              and (not needs_guidance or bool(result.get("guidance"))))
        check.report(ok, f"Kiểm tra tin \"{text[:40]}\"",
                     f"checked_by={result['checked_by']}, mức={result['risk_level']}, "
                     f"{len(result.get('guidance') or [])} bước, {len(result.get('sources') or [])} nguồn, {seconds:.1f}s")


def check_case(api: Api, check: Check) -> None:
    created = api.call("POST", "/cases", status=201, idempotent=True,
                       json={"reporter_role": "victim", "consent": {"accepted": True, "version": "hackathon-v1"}})
    case_id, token = created["case"]["id"], created["access_token"]
    base = f"/cases/{case_id}"
    try:
        def process(paths: list[Path]) -> dict:
            files = [("files", (path.name, path.read_bytes(), "image/png")) for path in paths]
            api.call("POST", base + "/evidence/images", status=201, token=token, files=files)
            started = time.perf_counter()
            result = api.call("POST", base + "/processing", token=token, idempotent=True)
            result["seconds"] = time.perf_counter() - started
            return result

        first = process(sorted(LAN.glob("img-*.png")))
        check.report(first["failed_evidence_count"] == 0, "Đọc 6 ảnh ca chị Lan bằng AI",
                     f"{first['processed_evidence_count']} chứng cứ, {first['seconds']:.0f}s")
        review = api.call("GET", base + "/review", token=token)
        amounts = sorted(tx["amount_vnd"] for tx in review["transactions"])
        check.report(amounts == [200_000, 260_000, 1_500_000, 5_000_000],
                     "Đúng 4 giao dịch, không có dòng trùng từ sao kê", f"{amounts}")
        five = next((tx for tx in review["transactions"] if tx["amount_vnd"] == 5_000_000), None)
        if five and not five["transaction_code"] and not five.get("suggested_transaction_code"):
            process([FOLLOWUP])
            review = api.call("GET", base + "/review", token=token)
            five = next((tx for tx in review["transactions"] if tx["amount_vnd"] == 5_000_000), None)
            check.report(len(review["transactions"]) == 4, "Ảnh bổ sung không tạo giao dịch trùng",
                         f"{len(review['transactions'])} giao dịch")
        if five and not five["transaction_code"] and five.get("suggested_transaction_code"):
            api.call("PATCH", base + f"/transactions/{five['id']}", token=token, if_match=five["version"],
                     json={"transaction_code": five["suggested_transaction_code"]})
        check.report(bool(five and (five["transaction_code"] or five.get("suggested_transaction_code"))),
                     "Có mã giao dịch của khoản 5.000.000đ")

        api.call("PUT", base + "/reporter", token=token, json={"full_name": "Nguyễn Thị Lan", "phone": "0912345678"})
        expected = expected_by_amount()
        questions = api.call("GET", base + "/follow-up-questions", token=token)["items"]
        by_tx = {tx["id"]: tx for tx in api.call("GET", base + "/review", token=token)["transactions"]}
        written = {q["written_by"] for q in questions}
        check.report(len(questions) <= 3, "Tối đa 3 câu hỏi bổ sung",
                     f"{len(questions)} câu, viết bởi {sorted(written) or '-'}")
        for question in questions:
            if question["status"] != "pending":
                continue
            target = question.get("target_field")
            tx = next((by_tx[i] for i in question.get("transaction_ids", []) if i in by_tx), None)
            value = answer_value(target, expected[tx["amount_vnd"]]) if target and tx and tx["amount_vnd"] in expected else None
            if value is None:
                api.call("PUT", base + f"/follow-up-questions/{question['id']}/skip", token=token)
            else:
                api.call("PUT", base + f"/follow-up-questions/{question['id']}/answer", token=token,
                         json={"answer": {"value": value}})

        review = api.call("GET", base + "/review", token=token)
        conflicted = {c["field_key"]: c["field_ids"] for c in review["conflicts"]}
        for field in review["fields"]:
            ids = conflicted.get(field["field_key"])
            if field["status"] == "conflict" and ids:
                action = "confirm" if field["id"] == ids[0] else "reject"
                api.call("PATCH", base + f"/fields/{field['id']}", token=token, if_match=field["version"],
                         json={"action": action})
        for tx in api.call("GET", base + "/timeline", token=token)["transactions"]:
            if not tx["is_confirmed"]:
                api.call("PATCH", base + f"/transactions/{tx['id']}", token=token, if_match=tx["version"],
                         json={"confirm": True})
        confirmed = api.call("POST", base + "/confirm", token=token)
        loss = confirmed["totals"]["loss_vnd"]
        check.report(loss == EXPECTED_LOSS, "Thiệt hại sau khi xác nhận", f"{loss:,}đ (đúng là {EXPECTED_LOSS:,}đ)")

        items = api.call("GET", base + "/action-items", token=token)["items"]
        check.report(len(items) >= 4 and all(item.get("sources") for item in items),
                     "Việc cần làm có nguồn", f"{len(items)} việc: {', '.join(i['title'] for i in items)[:200]}")
        started = time.perf_counter()
        planned = api.call("PUT", base + "/narrative", token=token, json={"content": STORY})
        new_items = planned.get("items", [])
        check.report(planned.get("planned_by") == "ai" and len(new_items) > len(items),
                     "Lời kể giúp AI chọn thêm việc",
                     f"planned_by={planned.get('planned_by')}, {len(items)} thành {len(new_items)} việc, "
                     f"{time.perf_counter() - started:.0f}s")

        docs = api.call("POST", base + "/documents", status=201, token=token, idempotent=True,
                        json={"document_types": ["statement", "trace_request", "evidence_index"]})["items"]
        good = 0
        for document in docs:
            access = api.call("GET", base + f"/documents/{document['id']}/content", token=token)
            if api.download(access["url"]).startswith(b"%PDF"):
                good += 1
        check.report(good == len(docs) and good >= 3, "Tạo và tải được PDF", f"{good}/{len(docs)} file")
    finally:
        try:
            api.call("DELETE", base, token=token)
            print("Đã xóa vụ thử.", flush=True)
        except RuntimeError as exc:
            print(f"Chưa xóa được vụ thử ({exc}); vụ sẽ tự xóa sau 24 giờ.", flush=True)


def main() -> int:
    if len(sys.argv) != 2:
        print("Cách dùng: python scripts/smoke_deploy.py https://dia-chi-backend")
        return 2
    api, check = Api(sys.argv[1]), Check()
    try:
        check_public(api, check)
        check_case(api, check)
    except RuntimeError as exc:
        check.report(False, "Luồng bị dừng", str(exc))
    print(f"\nKết quả: {'ĐẠT HẾT' if not check.failed else f'{check.failed} mục KHÔNG ĐẠT'}", flush=True)
    return 1 if check.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
