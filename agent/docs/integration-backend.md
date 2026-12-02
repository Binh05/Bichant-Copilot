# Nối thư viện agent vào backend (cho B)

Tài liệu bám theo nhánh `feat/hackathon-runnable-backend` (commit `62ad764`, 02/12/2026 23:45). Thư viện
`giovang_agent` (thư mục `agent/`) là Python thuần, gọi trong cùng tiến trình với FastAPI. Không thêm service, hàng
đợi hay sự kiện. Mỗi chỗ nối thay một adapter hoặc một hàm sẵn có của B. Luồng request, bảng, auth, idempotency và
ETag của B giữ nguyên.

Tài liệu cho C ở `agent/docs/integration-frontend.md`. Các trường mới ghi dưới đây (ví dụ `sources`) là thứ C sẽ hiện.

## 1. Việc cần làm, theo thứ tự

| Bước | Việc | File của B | Ước lượng | Ưu tiên |
|---|---|---|---|---|
| 0 | Cài thư viện, biến môi trường | `backend/pyproject.toml`, `uv.lock`, `.env` | 15 phút | P0 |
| 1a | Đọc ảnh bằng bộ đọc Giờ Vàng, từng ảnh một | `platform/llm/giovang.py` (mới), `platform/llm/client.py` | 30 phút | P0 |
| 1b | Đọc mọi ảnh đang chờ trong một lần gọi, ghi chú bill giả | `casework/application/processing.py`, `ports.py`, review | 2 giờ | P0, trước khi quay video |
| 2 | Sửa khóa trùng giao dịch | `casework/application/processing.py` | 15 phút | P0 |
| 3 | Kiểm tra tin nhắn bằng AI | `features/safety/*`, `interfaces/mcp/checks.py` | 1 giờ | P0 |
| 4 | Checklist và việc cần làm có nguồn, có hạn | `safety/service.py`, `casework/domain/action_plan.py`, `derived_data.py`, migration | 1,5 giờ | P0 |
| 5 | Dockerfile, docker-compose (hiện là file rỗng) | `backend/Dockerfile`, `docker-compose.yml`, `.dockerignore` | 45 phút | P0 |
| 6 | Lời kể: AI chọn thêm việc hợp với vụ | use case và endpoint mới | 1 giờ | P1, nên có trong video |
| 7 | Hồ sơ theo mẫu thật (đơn trình báo, Mẫu 08/TKTC) | `casework/application/documents.py` | 1,5 giờ | P1 |
| 8 | Câu hỏi bổ sung do agent chọn, tóm tắt cụm bằng AI | | | Để sau 03/12 |

Ước lượng là thời gian viết code, chưa tính sửa test cũ. Làm theo thứ tự: mỗi bước chạy được riêng, bước sau không
phá bước trước.

Thiết kế API vẫn do B quyết. Các trường và endpoint mới mà phần agent cần đều nằm ở mục 14. B cập nhật
`backend/docs/api/*.md` và `backend/docs/frontend-integration.md` theo mục đó, để C chỉ cần đọc tài liệu API của B.

## 2. Thư viện có hợp luật dự án của B không

| Luật trong `backend/.kiro/steering/project-rules.md` | Thư viện |
|---|---|
| Runtime không phải multi-agent | Chỉ có một agent, chạy như một lời gọi hàm. Công cụ của agent chỉ sửa trạng thái vụ trong bộ nhớ (chọn câu hỏi, chọn việc), không đụng DB, file hay mạng |
| Không Kafka, event, queue, SSE | Gọi đồng bộ, trả kết quả cuối. Không phát sự kiện |
| Vision reader chỉ nhận ảnh, trả JSON theo schema | Bộ đọc không có công cụ hành động. Nó dùng một khuôn JSON đầu ra duy nhất (`submit_case_reading`) làm structured output; khuôn này không chạy gì. Đầu ra qua Pydantic của thư viện rồi qua `VisionExtraction` của B |
| Không đưa chữ thô trong ảnh cho agent điều phối | Agent chỉ thấy số, giờ, mã enum và id |
| Model không tính tiền, không quyết định trạng thái | Tiền do code tính. Model chỉ đọc ảnh, chọn câu hỏi, chọn việc từ danh sách có nguồn, viết đoạn diễn biến |
| Chỉ dữ liệu đã xác nhận vào hồ sơ | Kế hoạch và hồ sơ chỉ dùng giao dịch đã xác nhận |
| Không log PII | Sổ chi tiêu chỉ ghi số token, tiền, id. Gọi OpenAI với `store: false` |
| Không comment, docstring trong `backend/app` | Code mẫu dưới đây không có comment. Thư viện nằm ở `agent/`, test kiến trúc của B không quét thư mục này |
| `platform` không import feature | Adapter đọc ảnh nằm ở `platform/llm`, chỉ import thư viện và schema của platform |

Các file rỗng trong `backend/app/agent/` không cần nữa. Xóa hoặc để nguyên đều được.

## 3. Bước 0: cài thư viện và biến môi trường

```powershell
cd backend
uv add --editable ../agent
```

Lệnh này thêm `giovang-agent` vào `dependencies`, thêm `[tool.uv.sources] giovang-agent = { path = "../agent",
editable = true }` và cập nhật `uv.lock`. Commit cả hai file. Thư viện cần Python 3.11 trở lên (B dùng 3.12) và các gói
`pydantic`, `boto3` (B đã có), `pillow` (mới).

Thêm vào `backend/.env`. `Settings` của B bỏ qua biến lạ (`extra="ignore"`), nên không cần khai báo trong `config.py`.

| Biến | Giá trị | Ghi chú |
|---|---|---|
| `OPENAI_API_KEY` | khóa OpenAI | Bắt buộc. Không log, không đưa vào image |
| `GIOVANG_MODEL_ID_GPT_6_1_TERRA` | `gpt-6.1-terra` | Bắt buộc |
| `GIOVANG_READER_MODEL`, `GIOVANG_AGENT_MODEL`, `GIOVANG_CHECKER_MODEL` | để trống | Trống thì dùng Terra |
| `GIOVANG_DAILY_BUDGET_USD` | `5` | Trần tiền mỗi ngày (giờ Việt Nam). Vượt trần thì đọc ảnh trả 503, kiểm tra tin nhắn rơi về luật |
| `GIOVANG_MAX_CALLS_PER_CASE` | `40` | Trần số lần gọi model mỗi vụ mỗi ngày |
| `GIOVANG_USAGE_LOG` | `/data/giovang/usage.jsonl` | Sổ chi tiêu. Phải nằm trên volume bền và mọi tiến trình dùng chung một file, nếu không trần tiền sai |
| `VISION_PROVIDER` | `giovang` | Giá trị mới, xem bước 1 |
| `VISION_TIMEOUT_SECONDS` | `90` | Một lần đọc mất 10-40 giây |

`Settings` của B đọc `.env` vào đối tượng `Settings`, không đưa vào `os.environ`. Thư viện đọc `os.environ`. Vì vậy:

- Chạy máy: `uv run --env-file .env uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`.
- Docker: `env_file` trong compose (bước 5).

Ba quy tắc khi gọi thư viện:

1. **Thư viện là code đồng bộ** (gọi HTTP chặn). Luôn gọi qua `await asyncio.to_thread(...)`, như `SimplePdfRenderer`
   đang làm. Không gọi thẳng trong `async def`, nếu không cả server đứng chờ.
2. **Tạo `default_client()` cho mỗi lần gọi.** Không dùng chung một client giữa các luồng.
3. **Lỗi model.** `read_case` ném `LLMError` (kể cả hết trần tiền): đổi thành `VisionProviderError`, `VisionReader` của B
   sẽ trả `503 MODEL_UNAVAILABLE`. `check_message`, `advance`, `prepare_documents` không ném lỗi model: chúng tự rơi về
   luật hoặc câu mẫu và vẫn trả kết quả.

Giữ lời gọi model ngoài transaction DB, như `process_case` đang làm: đọc dữ liệu trong một transaction, gọi thư viện,
rồi ghi trong transaction thứ hai.

## 4. Bước 1: đọc ảnh

### 1a. Từng ảnh một (chạy được ngay)

`VisionReader` của B giữ nguyên toàn bộ kiểm tra: magic bytes, 5 MiB, timeout, giới hạn đầu ra, parse, validate và đổi
lỗi. Chỉ thay nhà cung cấp: `GioVangVisionProvider.extract()` trả JSON đúng khuôn `VisionExtraction`.

`backend/app/platform/llm/giovang.py`:

```python
import asyncio
import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

from giovang_agent.config import model_for
from giovang_agent.llm import LLMError, default_budget, default_client
from giovang_agent.reader import CaseImage, read_case
from giovang_agent.schemas import VN_TZ, Bank, Confidence, ContactKind, Direction, TxRole
from giovang_agent.tools import to_case_records

from app.platform.llm.errors import VisionProviderError

CONFIDENCE: Final = {Confidence.HIGH: 0.9, Confidence.MEDIUM: 0.6, Confidence.LOW: 0.3}
DIRECTIONS: Final = {Direction.OUT: "outgoing", Direction.IN: "incoming"}
SKIPPED_ROLES: Final = frozenset({TxRole.UNRELATED, TxRole.DUPLICATE})
CONTACT_KEYS: Final = {ContactKind.PHONE: "contact.phone", ContactKind.LINK: "contact.url"}


def _bank(value: Bank | None) -> str | None:
    return None if value in (None, Bank.OTHER) else value.value


def _account(number: str | None, bank: Bank | None) -> dict[str, Any] | None:
    return {"account_number": number, "bank_code": _bank(bank)} if number else None


def transaction_row(item: Any) -> dict[str, Any] | None:
    if item.role.value in SKIPPED_ROLES or item.direction.value is None or item.amount_vnd.value is None:
        return None
    occurred_at = item.occurred_at.value
    return {
        "direction": DIRECTIONS[item.direction.value],
        "amount_vnd": item.amount_vnd.value,
        "occurred_at": occurred_at.isoformat() if occurred_at else None,
        "transaction_code": item.transaction_ref.value,
        "bank_name": _bank(item.own_bank.value),
        "counterparty_name": item.counterparty_name.value,
        "counterparty_account": _account(item.counterparty_account.value, item.counterparty_bank.value),
        "confidence": min(CONFIDENCE[item.direction.confidence], CONFIDENCE[item.amount_vnd.confidence]),
    }


def contact_field(contact: Any) -> dict[str, Any] | None:
    key = CONTACT_KEYS.get(contact.kind)
    value = contact.value.value
    if key is None or not value:
        return None
    if key == "contact.url" and not value.lower().startswith(("http://", "https://")):
        value = f"https://{value}"
    return {"field_key": key, "value": value, "confidence": CONFIDENCE[contact.value.confidence]}


def read_image(image: bytes, mime_type: str) -> dict[str, Any]:
    try:
        result = read_case(
            default_client(),
            [CaseImage(image_id="img-1", data=image, mime=mime_type)],
            model=model_for("reader"),
            case_id="img-" + hashlib.sha256(image).hexdigest()[:16],
            now=datetime.now(VN_TZ),
            budget=default_budget(),
        )
    except LLMError as exc:
        raise VisionProviderError from exc
    transactions, contacts = to_case_records(result.reading)
    return {
        "fields": [field for field in map(contact_field, contacts) if field],
        "transactions": [row for row in map(transaction_row, transactions) if row],
    }


class GioVangVisionProvider:
    async def extract(self, image: bytes, mime_type: str, response_schema: Mapping[str, Any]) -> str:
        return json.dumps(await asyncio.to_thread(read_image, image, mime_type), ensure_ascii=False)
```

`backend/app/platform/llm/client.py`, trong `build_vision_provider`, thêm nhánh đầu tiên:

```python
GIOVANG_PROVIDER: Final = "giovang"

    if settings.vision_provider == GIOVANG_PROVIDER:
        return GioVangVisionProvider()
```

Đổi dữ liệu từ thư viện sang `VisionExtraction`:

| Thư viện (`to_case_records`) | `VisionTransaction` của B |
|---|---|
| `direction` `out` / `in` | `outgoing` / `incoming` |
| `amount_vnd` | `amount_vnd`. Dòng không có số tiền hoặc chiều tiền bị bỏ |
| `occurred_at` (có múi giờ) | `occurred_at` |
| `transaction_ref` (4-40 ký tự) | `transaction_code` |
| `own_bank` (mã như `VCB`, `TCB`, `MBB`, `MOMO`; `OTHER` thành rỗng) | `bank_name` |
| `counterparty_name`, `counterparty_account` (6-19 chữ số), `counterparty_bank` | `counterparty_name`, `counterparty_account {account_number, bank_code}` |
| độ tin cậy `high` / `medium` / `low` | `confidence` 0,9 / 0,6 / 0,3 (lấy mức thấp hơn của chiều tiền và số tiền) |
| liên hệ `phone`, `link` | trường `contact.phone`, `contact.url` (thêm `https://` nếu thiếu) |
| `role` `unrelated`, `duplicate` | bỏ, không tạo giao dịch |

Một số dòng bị bỏ có chủ đích:

- **Biên lai người kia gửi trong tin nhắn** (bill có thể giả, `shown_only_as_claim`): thư viện đặt vai trò `unrelated`,
  adapter bỏ. Thiệt hại vì thế không tính tiền từ bill giả.
- **Dòng sao kê không thuộc vụ** (lương, tiền điện) và **dòng trùng** trong cùng ảnh: bỏ.
- **Họ tên, số điện thoại nạn nhân:** bộ đọc không đọc. Ba câu hỏi bắt buộc trong `gaps.py` của B sẽ hỏi.

Mỗi ảnh mất khoảng 8-15 giây. `_extract_all` đang đọc tuần tự, nên 6 ảnh có thể mất 60-90 giây. Nếu chưa làm 1b, cho
đọc song song tối đa 3 ảnh:

```python
async def _extract_all(runtime: Runtime, targets: Sequence[Evidence]) -> dict[UUID, ExtractionDrafts]:
    gate = asyncio.Semaphore(3)

    async def one(evidence: Evidence) -> tuple[UUID, ExtractionDrafts]:
        async with gate:
            try:
                return evidence.id, await _extract(runtime, evidence)
            except AppException as exc:
                raise EvidenceFailed(evidence.id, exc) from exc

    return dict(await asyncio.gather(*(one(item) for item in targets)))
```

### 1b. Đọc mọi ảnh đang chờ trong một lần gọi (làm trước khi quay video)

Mọi số đo của bộ đọc đều đo theo cách này: thiệt hại tạm tính đúng 14/15 vụ, đọc đúng 182/182 trường, nhận ra 2/2 bill
giả trong bài VOV. Đọc từng ảnh riêng thì model mất bối cảnh giữa các ảnh. Đã biết ba lỗi:

- **Bill giả gửi thành ảnh riêng** (không nằm trong ảnh chat): đứng một mình trông như biên lai thật, có thể bị tính thành
  giao dịch.
- **Khoản "lãi" kẻ lừa chuyển trước** (ca chị Lan, 260.000đ): cần đọc cùng ảnh chat mới biết đó là tiền mồi.
- **Sao kê liệt kê lại các lần chuyển đã có biên lai:** đọc riêng thì ra hai dòng cho một lần chuyển (bước 2 chặn bớt).

Đọc cả lô còn nhanh hơn: một lần gọi 15-40 giây cho tới 10 ảnh, thay cho N lần gọi.

Cách làm:

1. **Thêm cổng nối.** Thêm một phương thức cổng nhận cả lô, ví dụ `read_many(case_id, images)`, với `images` là các bộ
   `(evidence_id, bytes, mime)`. Phương thức trả `VisionExtraction` cho từng chứng cứ, kèm danh sách ghi chú.
2. **Viết hàm đọc cả lô.** Hàm này nằm trong `giovang.py` và dùng lại `transaction_row`, `contact_field` ở trên:

```python
def read_batch(case_id: str, images: Sequence[tuple[str, bytes, str]]) -> dict[str, Any]:
    try:
        result = read_case(
            default_client(),
            [CaseImage(image_id=evidence_id, data=data, mime=mime) for evidence_id, data, mime in images],
            model=model_for("reader"),
            case_id=case_id,
            now=datetime.now(VN_TZ),
            budget=default_budget(),
        )
    except LLMError as exc:
        raise VisionProviderError from exc
    transactions, contacts = to_case_records(result.reading)
    items = {evidence_id: {"fields": [], "transactions": []} for evidence_id, _, _ in images}
    notes = []
    for item in transactions:
        owner = item.source_image_ids[0] if item.source_image_ids else None
        if owner not in items:
            continue
        if any(doubt.reason == DoubtReason.CLAIMED_RECEIPT for doubt in item.reader_doubts):
            notes.append({"evidence_id": owner, "message": (
                f"Ảnh biên lai {format_vnd(item.amount_vnd.value or 0)} trong tin nhắn có thể là bill giả, "
                "chưa tính vào thiệt hại.")})
            continue
        row = transaction_row(item)
        if row:
            items[owner]["transactions"].append(row)
    for contact in contacts:
        field = contact_field(contact)
        if field and contact.value.source_image_id in items:
            items[contact.value.source_image_id]["fields"].append(field)
    return {"items": items, "notes": notes}
```

   Import thêm `Sequence` từ `collections.abc`, `DoubtReason` từ `giovang_agent.schemas` và `format_vnd` từ
   `giovang_agent.tools`. `case_id` và
   `evidence_id` dùng chuỗi UUID của B (khớp mẫu `^[A-Za-z0-9_-]{1,40}$`). Mỗi lần gọi tối đa 10 ảnh, bằng giới hạn của B.
3. **Sửa luồng xử lý.** Trong `processing.py`, `_extract_all` gọi `read_many` một lần cho các ảnh đang chờ, rồi dùng
   `from_vision(VisionExtraction.model_validate(items[str(evidence.id)]))` cho từng chứng cứ. Văn bản vẫn dùng
   `from_text`.
4. **Lưu và trả ghi chú.** Lưu `notes`, ví dụ cột `evidence.reader_note TEXT` hoặc `cases.reader_notes JSONB`. `GET /review`
   trả thêm `notes: [{evidence_id, message}]` để C hiện cảnh báo bill giả.

## 5. Bước 2: khóa trùng giao dịch

`_transaction_identity` của B gồm `(direction, amount_vnd, occurred_at, transaction_code)`. Biên lai có mã giao dịch,
còn dòng sao kê của cùng lần chuyển thường không có mã, hoặc giờ lệch một phút. Hai dòng vì thế không gộp được, và nếu
người dùng xác nhận cả hai thì thiệt hại bị nhân đôi.

Coi hai dòng là một khi cùng chiều, cùng số tiền, lệch giờ không quá 2 phút, và mã giống nhau hoặc một bên không có mã:

```python
DUPLICATE_WINDOW = timedelta(minutes=2)


def same_transaction(a: Transaction, b: Transaction) -> bool:
    return (
        a.direction is b.direction
        and a.amount_vnd == b.amount_vnd
        and abs(a.occurred_at - b.occurred_at) <= DUPLICATE_WINDOW
        and (not a.transaction_code or not b.transaction_code or a.transaction_code == b.transaction_code)
    )
```

Trong `_run_extraction`, thay tập `seen_transactions` bằng danh sách giao dịch đã có, rồi bỏ ứng viên khi
`any(same_transaction(candidate, known) for known in existing)`. Hai lần chuyển thật cùng số tiền trong 2 phút hiếm gặp;
người dùng tự sửa ở màn xem lại.

## 6. Bước 3: kiểm tra tin nhắn bằng AI

`features/safety/schemas.py`: thêm khuôn nguồn và các trường mới. Các trường mới đều có mặc định, nên client cũ không vỡ.

```python
class SourceRefData(BaseModel):
    org: str
    label: str
    title: str
    url: str
    published: str


class ChecklistItem(BaseModel):
    code: str
    priority: int
    title: str
    instructions: str
    sources: list[SourceRefData] = Field(default_factory=list)


class ScamCheckResult(BaseModel):
    risk_level: RiskLevel
    matched_patterns: list[ScamPattern]
    reasons: list[str]
    recommended_actions: list[str]
    wrong_transfer_guidance: str | None
    disclaimer: str
    advice: str = ""
    categories: list[str] = Field(default_factory=list)
    guidance: list[str] = Field(default_factory=list)
    sources: list[SourceRefData] = Field(default_factory=list)
```

`features/safety/service.py`: `check_message` thành `async`.

```python
AGENT_PATTERNS = {
    "withdrawal_fee": rules.ScamPattern.WITHDRAWAL_FEE,
    "recovery_service": rules.ScamPattern.RECOVERY_SERVICE_FEE,
    "refund_other_account": rules.ScamPattern.WRONG_TRANSFER_REDIRECT,
    "otp_or_credentials": rules.ScamPattern.OTP_OR_PASSWORD_REQUEST,
    "impersonation": rules.ScamPattern.IMPERSONATION,
}
CATEGORY_TEXT = {
    "withdrawal_fee": "Đòi nộp phí để rút tiền",
    "recovery_service": "Hứa lấy lại tiền đã mất",
    "refund_other_account": "Báo chuyển nhầm, đòi hoàn sang tài khoản khác",
    "impersonation": "Giả làm người khác (người quen, cơ quan, ngân hàng)",
    "otp_or_credentials": "Đòi mã OTP, mật khẩu",
    "phishing_link": "Đường link giả",
    "fake_loan": "Cho vay giả",
    "prize": "Trúng thưởng giả",
    "task_or_job": "Việc làm, nhiệm vụ cần đặt cọc",
    "investment": "Mời đầu tư",
    "shopping": "Mua bán, đặt cọc",
}


def agent_verdict(content: str) -> ScamVerdict:
    return agent_check_message(default_client(), text=content)


async def check_message(request: ScamCheckRequest) -> ScamCheckResult:
    verdict = await asyncio.to_thread(agent_verdict, request.content)
    categories = [item.value for item in verdict.categories]
    patterns = [AGENT_PATTERNS[item] for item in categories if item in AGENT_PATTERNS]
    if any(signal.value == "urgency_pressure" for signal in verdict.signals):
        patterns.append(rules.ScamPattern.URGENCY_PRESSURE)
    return ScamCheckResult(
        risk_level=verdict.risk.value,
        matched_patterns=list(dict.fromkeys(patterns)),
        reasons=[CATEGORY_TEXT[item] for item in categories if item in CATEGORY_TEXT],
        recommended_actions=[verdict.advice],
        wrong_transfer_guidance="\n".join(verdict.guidance) or None,
        disclaimer=rules.NO_MATCH_DISCLAIMER if verdict.risk.value == "low" else rules.MATCHED_DISCLAIMER,
        advice=verdict.advice,
        categories=categories,
        guidance=list(verdict.guidance),
        sources=[SourceRefData(**source.model_dump()) for source in verdict.sources],
    )
```

Import: `from giovang_agent.checker import check_message as agent_check_message`, `from giovang_agent.llm import
default_client`, `from giovang_agent.schemas import ScamVerdict`.

Sau đó sửa ba chỗ gọi:

- `safety/api.py`: `async def check_scam_message(...)` trả `await service.check_message(request)`.
- `safety/router.py`: `success_response(request, await service.check_message(payload))`.
- `interfaces/mcp/checks.py`, trong `run_message_check`: `return await check_scam_message(request)`.

Kết quả:

- Một lần kiểm tra tốn khoảng 0,0017 USD và mất khoảng 7,5 giây (trung vị). Trên bộ holdout 130 tin, bản này bắt 49/50
  tin nguy hiểm và báo nhầm 2/50 tin thường.
- Thiếu khóa, mất mạng hay hết trần tiền thì thư viện rơi về luật của chính nó. Endpoint vẫn trả 200.
- `advice` chỉ dựa trên tập kiến thức có nguồn. `sources` là bài báo hoặc trang chính thức C hiện làm link.
- Ảnh chụp tin nhắn (P1): thêm `POST /scam-checks/image` (multipart, kiểm magic bytes và 5 MiB như upload), gọi
  `agent_check_message(default_client(), image=CaseImage(image_id="msg", data=..., mime=...))`.

Test cũ của safety đang kiểm câu chữ theo luật của B, nên sẽ đổi kết quả. Trong test, thay `service.agent_verdict` bằng
`giovang_agent.tools.evaluate_rules` (chỉ chạy luật, không gọi mạng), rồi sửa kỳ vọng theo bảng ánh xạ ở trên.

## 7. Bước 4: checklist và việc cần làm có nguồn

### 4a. Checklist khẩn cấp (không gọi AI, không đụng DB)

```python
def _sources(refs: Sequence[SourceRef]) -> list[SourceRefData]:
    return [SourceRefData(**ref.model_dump()) for ref in refs]


def build_checklist(scenario: ChecklistScenario | None) -> ChecklistData:
    if scenario == "wrong_transfer":
        sources = _sources(knowledge.source_refs(MISTAKEN_TRANSFER_CARDS))
        return ChecklistData(
            items=[
                ChecklistItem(code=f"WRONG_TRANSFER_{number}", priority=100 - number, title=step,
                              instructions="", sources=sources)
                for number, step in enumerate(MISTAKEN_TRANSFER_GUIDANCE, start=1)
            ]
        )
    plan = build_plan([], now=datetime.now(VN_TZ))
    return ChecklistData(
        items=[
            ChecklistItem(code=item.id, priority=100 - index, title=item.title, instructions=item.detail,
                          sources=_sources(item.sources))
            for index, item in enumerate(plan)
        ]
    )
```

Import:
- `from giovang_agent import knowledge`
- `from giovang_agent.checker import MISTAKEN_TRANSFER_CARDS, MISTAKEN_TRANSFER_GUIDANCE`
- `from giovang_agent.schemas import VN_TZ, SourceRef`
- `from giovang_agent.tools import build_plan`

Kết quả là 4 việc bắt buộc: không chuyển thêm, gọi tổng đài ngân hàng, giữ chứng cứ, trình báo công an. Mỗi việc có câu
chữ đã đối chiếu với bài nguồn (`docs/knowledge-sources.md`). Danh sách cũ của B có câu "mã PIN"; lần kiểm nguồn ngày
02/12 không thấy bài nào nói câu đó. Test checklist cũ của B kiểm mã và câu chữ cũ, nên cần sửa kỳ vọng.

### 4b. Kế hoạch khi xác nhận vụ

Thay `casework/domain/action_plan.py`:

```python
GROUP_BASE = {1: 90, 2: 60, 3: 30}
BANK_BY_NAME = {name.casefold(): bank for bank, name in BANK_NAMES.items()}


@dataclass(frozen=True, slots=True)
class ActionDraft:
    rule_code: str
    title: str
    instructions: str
    priority: int
    due_at: datetime | None
    sources: tuple[dict[str, Any], ...]


def agent_bank(name: str | None) -> Bank | None:
    if not name:
        return None
    text = name.strip()
    try:
        return Bank(text.upper())
    except ValueError:
        return BANK_BY_NAME.get(text.casefold(), Bank.OTHER)


def _confirmed(value: object) -> dict[str, object]:
    return {"value": value, "confidence": "high", "confirmed": True}


def agent_transactions(transactions: Sequence[Transaction]) -> list[AgentTransaction]:
    return [
        AgentTransaction.model_validate(
            {
                "id": str(item.id),
                "direction": _confirmed("out" if item.direction is Direction.OUTGOING else "in"),
                "amount_vnd": _confirmed(item.amount_vnd),
                "occurred_at": _confirmed(item.occurred_at),
                "own_bank": _confirmed(agent_bank(item.bank_name)),
                "role": _confirmed("scam_transfer" if item.direction is Direction.OUTGOING else "bait_received"),
            }
        )
        for item in transactions
        if item.is_confirmed
    ]


def drafts_from_plan(items: Sequence[PlanItem]) -> list[ActionDraft]:
    used = {1: 0, 2: 0, 3: 0}
    drafts = []
    for item in items:
        drafts.append(
            ActionDraft(
                rule_code=item.id,
                title=item.title,
                instructions=item.detail,
                priority=GROUP_BASE[item.priority] - used[item.priority],
                due_at=item.due_at,
                sources=tuple(source.model_dump() for source in item.sources),
            )
        )
        used[item.priority] += 1
    return drafts


def build_action_plan(transactions: Sequence[Transaction], now: datetime) -> list[ActionDraft]:
    return drafts_from_plan(build_plan(agent_transactions(transactions), now=now))
```

Import:
- `from giovang_agent.schemas import BANK_NAMES, Bank, PlanItem`
- `from giovang_agent.schemas import Transaction as AgentTransaction`
- `from giovang_agent.tools import build_plan`

`agent_transactions` chỉ chuyển các trường mà kế hoạch cần. Mã giao dịch và tên người nhận có ràng buộc định dạng chặt
hơn của B, nên không chuyển ở bước này.

Các chỗ khác cần sửa:

1. **`derived_data.sync_action_plan`.** Gọi `build_action_plan(confirmed_transactions(transactions), now)` và gán
   `due_at=draft.due_at`, `sources=draft.sources` khi tạo `ActionItem`. Cách đồng bộ theo `rule_code` của B giữ nguyên:
   việc đã làm được giữ, việc không còn thì xóa nếu còn `pending`.
2. **Bản ghi việc.** Thêm `sources` vào `ActionItem` (record), `ActionItemModel` (cột `JSONB`), repository,
   `ActionItemView` và `ActionItemSchema`. Thêm khuôn `SourceRefSchema` trong `casework/web/schemas`, cùng 5 trường như
   ở bước 3.
3. **Migration** `backend/alembic/upgrades/003_action_item_sources.sql` (kèm file `.down.sql`), rồi cập nhật
   `schema.sql`:

```sql
ALTER TABLE action_items ADD COLUMN sources JSONB NOT NULL DEFAULT '[]'::jsonb;
```

Kế hoạch gồm các việc sau:

- **Việc bắt buộc:**
  - Không chuyển thêm.
  - Gọi tổng đài từng ngân hàng đã dùng để chuyển, ví dụ "Gọi tổng đài Vietcombank". Phần nội dung ghi luôn thiệt hại
    đã xác nhận.
  - Giữ chứng cứ.
  - Trình báo công an. Việc này là "Làm ngay" nếu còn trong giờ vàng.
- **Việc thêm theo tình huống:** "Kiểm tra số dư" khi có bill có thể giả (cần ghi chú ở bước 1b). Các việc AI chọn theo
  lời kể ở bước 6.

| Mức gấp của thư viện | `priority` ghi vào B | Hạn `due_at` | C hiện ở nhóm |
|---|---|---|---|
| 1 (làm ngay) | 90, 89, 88... theo thứ tự thư viện | Lần chuyển cuối + 30 phút; quá giờ vàng thì lúc lập + 30 phút | "Làm ngay" (`priority` từ 80) |
| 2 (trong hôm nay) | 60, 59... | Lúc lập + 24 giờ | "Trong hôm nay" (50-79) |
| 3 (khi có thời gian) | 30, 29... | Không có | "Khi có thời gian" (dưới 50) |

`rule_code` là id ổn định của việc, ví dụ `call_bank_hotline:VCB` hay `lock_vneid`. B đang sắp xếp theo `-priority`,
nên thứ tự trên màn hình đúng như thư viện trả.

## 8. Bước 5: Docker và chạy tới hết 11/12

`backend/Dockerfile`, `docker-compose.yml`, `frontend/Dockerfile` và `.env.example` ở gốc đều đang là file rỗng.

`.dockerignore` ở gốc repo. File này bắt buộc: nếu thiếu, `agent/.env` có khóa thật sẽ bị chép vào image.

```text
**/.env
**/.venv
**/__pycache__
agent/.usage
agent/eval/results
agent/eval/images/real
agent/eval/forms
frontend/node_modules
```

`backend/Dockerfile` (build từ gốc repo để thấy cả `agent/` và `backend/`):

```dockerfile
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY agent/ /app/agent/
COPY backend/ /app/backend/
WORKDIR /app/backend
RUN uv sync --frozen --no-dev
ENV PDF_FONT_PATH=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
EXPOSE 8000
CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

`docker-compose.yml`:

```yaml
services:
  backend:
    build: { context: ., dockerfile: backend/Dockerfile }
    env_file: backend/.env
    environment:
      GIOVANG_USAGE_LOG: /data/giovang/usage.jsonl
      STORAGE_LOCAL_ROOT: /data/storage
    volumes: ["giovang-data:/data"]
    ports: ["8000:8000"]
    restart: unless-stopped
  worker:
    build: { context: ., dockerfile: backend/Dockerfile }
    command: ["uv", "run", "python", "-m", "app.worker"]
    env_file: backend/.env
    environment:
      GIOVANG_USAGE_LOG: /data/giovang/usage.jsonl
      STORAGE_LOCAL_ROOT: /data/storage
    volumes: ["giovang-data:/data"]
    restart: unless-stopped
  frontend:
    build: { context: frontend }
    environment:
      NEXT_PUBLIC_API_ORIGIN: https://<miền-của-backend>
    ports: ["3000:3000"]
    restart: unless-stopped
volumes:
  giovang-data: {}
```

Ghi chú:

- `worker` và `backend` dùng chung volume. Worker xóa file khi vụ hết hạn 24 giờ, sổ chi tiêu cũng nằm trên volume này.
- Đặt `STORAGE_PUBLIC_BASE_URL` bằng địa chỉ công khai của backend để signed URL dùng được từ trình duyệt.
- Đặt `CORS_ALLOWED_ORIGINS` gồm `http://localhost:3000` (Next.js chạy máy) và miền thật của frontend.
- DB là Supabase bên ngoài (`DATABASE_*`). Chạy `uv run python scripts/init_db.py` một lần cho DB rỗng, rồi chạy các file
  trong `alembic/upgrades/`.
- Chi phí đo thật: đọc một vụ khoảng 0,009 USD, kiểm tra một tin khoảng 0,0017 USD, lời kể kèm lập lại kế hoạch khoảng
  0,006 USD. Với `GIOVANG_DAILY_BUDGET_USD=5`, mỗi ngày đủ khoảng 300 vụ.

## 9. Bước 6 (P1): lời kể giúp AI chọn thêm việc

Đây là chỗ agent thể hiện rõ nhất. Cùng một vụ, lời kể khác nhau cho ra kế hoạch khác nhau (đo bằng Terra ngày 02/12):

| Lời kể | AI chọn thêm |
|---|---|
| Giả công an, vẫn đang nhắn | Ngừng trả lời người kia; Dừng liên lạc với người tự xưng công an |
| Nhóm đầu tư | Cảnh giác "dịch vụ lấy lại tiền" |
| Cài ứng dụng, đọc OTP | Tạm dừng ngân hàng điện tử; Đổi mật khẩu các tài khoản |
| Chuyển nhầm | Giữ nguyên khoản tiền lạ đã nhận; Bị ép trả "lãi" thì báo công an |

Endpoint đề xuất: `PUT /cases/{case_id}/narrative`, body `{"content": "..."}` (1-5.000 ký tự), dùng case token.

1. **Lưu lời kể.** Lưu thành trường đã xác nhận `incident.summary`, giống cách `follow_ups.answer_question` tạo trường
   đã xác nhận. Khóa này B đã có, và hồ sơ của B dùng nó ở mục "Diễn biến sự việc".
2. **Chọn việc theo lời kể.** Nếu vụ đã `ready`, đọc giao dịch đã xác nhận trong một transaction. Ra ngoài transaction,
   gọi trong thread:

```python
def agent_plan(case: Case, transactions: Sequence[Transaction], story: str, now: datetime) -> tuple[list[PlanItem], list[str]]:
    state = CaseState(
        case_id=str(case.id),
        created_at=case.created_at,
        consent_at=case.consented_at,
        transactions=agent_transactions(transactions),
    )
    result = advance(state, {"type": "narrative_submitted"}, now=now, client=default_client(), narrative_text=story)
    return result.state.plan, [event.message for event in result.events]
```

3. **Ghi kế hoạch.** `drafts_from_plan(plan)` rồi đồng bộ vào `action_items` như bước 4. Trả danh sách việc mới. Có thể
   kèm `events`, các câu "AI đã làm gì" mà C hiện nhỏ bên dưới. Bỏ qua `result.new_questions`: agent có thể hỏi về mã
   giao dịch hay ngân hàng còn thiếu, nhưng B chưa nối câu hỏi của agent (mục 11).
4. **Khi xác nhận vụ.** Nếu `incident.summary` đã có, `sync_action_plan` gọi `agent_plan` với lời kể đó thay cho
   `build_action_plan`.

Thư viện không lưu lời kể: chỉ dùng lúc gọi và giữ lại các dữ kiện dạng enum (`state.narrative`). Lời kể mơ hồ như "họ
bảo tôi cài ứng dụng" (không nói đã cài) thì AI không thêm việc về ứng dụng lạ. C có ví dụ gợi ý cách viết.

## 10. Bước 7 (P1): hồ sơ theo mẫu thật

`documents.py` đang gọi `build_content(...)`. Với `statement` và `trace_request`, thay bằng đơn của thư viện:

- **`statement`:** đơn trình báo theo mẫu đơn tố giác (quốc hiệu, kính gửi, thông tin người trình báo, đối tượng, diễn
  biến, bảng giao dịch, số tiền bằng chữ, đề nghị, cam đoan, chỗ ký).
- **`trace_request`:** đơn đề nghị tra soát theo Mẫu 08/TKTC, mỗi ngân hàng một đơn, có số tiền bằng chữ.
- **`evidence_index`:** giữ của B.

```python
def agent_documents(case_id: UUID, victim: Victim, transactions: Sequence[AgentTransaction], now: datetime) -> CaseDocuments:
    state = CaseState(case_id=str(case_id), created_at=now, consent_at=now, victim=victim,
                      transactions=list(transactions))
    documents, _ = prepare_documents(state, now=now, client=default_client())
    return documents


def pdf_document(text: str) -> PdfDocument:
    lines = text.splitlines()
    return PdfDocument(title=lines[0], sections=[PdfSection(heading="", lines=lines[1:])], footer=DOCUMENT_DISCLAIMER)
```

Cách dùng kết quả:

- `statement`: `pdf_document(report_text(documents.police_report))`.
- `trace_request` của ngân hàng X: lấy đơn có `form.bank == agent_bank(X)` trong `documents.dispute_forms`, rồi
  `pdf_document(dispute_text(form))`. Không có đơn khớp thì dùng lại `build_content` của B.
- `prepare_documents` để model viết đoạn diễn biến khi mọi giao dịch đã xác nhận. Model lỗi thì dùng câu mẫu.

Hai điều kiện để đơn đủ thông tin:

- **Người trình báo.** `Victim(full_name=..., phone=..., address=...)` lấy từ trường đã xác nhận.
  - Tên chỉ gồm chữ và khoảng trắng, tối đa 64 ký tự.
  - Số điện thoại dạng `+84` hoặc `0` kèm 9-10 chữ số. Dạng `+84...` của B hợp lệ.
  - Không khớp thì để `None`, đơn in dòng chấm.
  - Ngày sinh, CCCD, nơi cấp chưa có ở B nên đơn in dòng chấm để người dùng viết tay. `cases.victim_profile` có sẵn nếu
    sau này muốn hỏi thêm.
- **Số tài khoản người nhận cho từng giao dịch.** Bảng `transactions` của B chưa lưu số tài khoản người nhận, chỉ có
  `counterparty_entity_id` và chưa nơi nào gán. Muốn đơn tra soát ghi "Số tài khoản thụ hưởng", thêm cột
  `transactions.counterparty_account JSONB` (lấy từ `VisionTransaction.counterparty_account` lúc tạo bản nháp). Sau đó
  `agent_transactions` chuyển thêm `counterparty_account` (chỉ chữ số, 6-19 ký tự) và `counterparty_bank`. Chưa làm thì
  đơn in dòng chấm ở chỗ đó.

## 11. Để sau 03/12

- **Câu hỏi bổ sung do agent chọn.** `advance` trả `new_questions`, mỗi câu trỏ tới trường của một giao dịch, ví dụ "Mã
  giao dịch của khoản 1.450.000đ lúc 17:02 là gì?". B cần ánh xạ câu trả lời vào trường giao dịch. Hiện B dùng 3 câu hỏi
  cố định trong `gaps.py`; vẫn chạy đúng.
- **Tóm tắt cụm cho bàn điều tra.** `cluster.summarize_cluster(client, cluster, now=now)` có thể thay `render_summary`.
- **Điểm khẩn cấp.** Giữ `hackathon-v1` của B.

## 12. Kiểm tra sau khi nối

```powershell
cd backend
uv run pytest -q
uv run ruff check .
```

Kiểm bằng tay, với khóa OpenAI thật:

1. **Kiểm tra tin nhắn:**
   - "Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé" ra mức đáng ngờ hoặc nguy hiểm, có `guidance`
     4 bước và `sources`.
   - "Chị cần nộp 12 triệu để rút tiền về tài khoản" ra mức nguy hiểm.
   - "Chiều nay đi ăn không?" ra mức thấp.
2. **Checklist:** `GET /emergency-checklist` trả 4 việc, việc nào cũng có `sources`. Với `?scenario=wrong_transfer`, trả 4
   bước, nguồn là Công an TP Hà Nội.
3. **Ca chị Lan.**
   - Tải `agent/eval/images/lan/img-1.png` tới `img-6.png`, chạy `POST /processing`, trả lời câu hỏi họ tên và số điện
     thoại, xác nhận các giao dịch.
   - Phải còn đúng 4 giao dịch: chuyển 200.000đ, 1.500.000đ, 5.000.000đ và nhận lại 260.000đ.
   - `POST /confirm` ra chuyển đi 6.700.000đ, nhận lại 260.000đ, thiệt hại 6.440.000đ.
   - Thấy dòng trùng từ ảnh sao kê, hoặc thiếu khoản 260.000đ, thì làm bước 1b.
4. **Việc cần làm:** 4 việc bắt buộc, có "Gọi tổng đài Vietcombank", mỗi việc có `sources`, các việc gấp có `due_at`.
5. **Bill giả:** Ảnh bài VOV chỉ có trên máy của A (không đưa vào repo vì là ảnh thật). Khoản 12.000.000đ trong bill
   không được thành giao dịch.
6. **Không có khóa:** bỏ `OPENAI_API_KEY`. `POST /processing` trả `503 MODEL_UNAVAILABLE`; kiểm tra tin nhắn vẫn trả kết
   quả theo luật.

Ảnh ca chị Lan ghi giờ 29/11/2026, nên khi chạy với giờ thật, mọi hạn đều đã quá. Cảnh "còn 18 phút" trong video cần ảnh
giao dịch mới chụp (xem tài liệu cho C).

## 13. Tra cứu nhanh

| Khái niệm | Thư viện | B |
|---|---|---|
| Chiều tiền | `out`, `in` | `outgoing`, `incoming` |
| Ngân hàng | mã `Bank` (`VCB`, `TCB`, `MBB`, `MOMO`...), tên hiển thị trong `schemas.BANK_NAMES` | `bank_name`, `bank_code` |
| Độ tin cậy | `high`, `medium`, `low` | 0,9; 0,6; 0,3 |
| Vai trò giao dịch | `scam_transfer`, `bait_received` được tính; `unrelated`, `duplicate` bị bỏ | mọi giao dịch đã xác nhận đều tính |
| Thiệt hại | `tools.compute_damage(..., confirmed_only=True).net_loss_vnd` | `max(out - in, 0)` |
| Mức gấp | `priority` 1 gấp nhất | `priority` lớn gấp hơn (bảng ở bước 4) |
| Nguồn | `SourceRef(org, label, title, url, published)` | `SourceRefData` / `SourceRefSchema` |
| Câu khuyên | `knowledge.py`, bảng ở `docs/knowledge-sources.md` | không tự viết thêm |

Khi không chắc cách gọi một hàm, xem `agent/devui/app.py`: giao diện thử gọi thư viện đúng như backend sẽ gọi. Chạy thử
thư viện riêng: `cd agent; .venv\Scripts\python -m pytest -q -p no:cacheprovider` (429 test, không gọi mạng).

## 14. Thay đổi API (B ghi vào tài liệu API, C dựa vào)

Mọi thay đổi đều là thêm. Trường cũ giữ nguyên, nên client cũ không vỡ. Envelope, auth, `Idempotency-Key`, `If-Match`
và mã lỗi theo quy ước hiện có của B.

| Endpoint | Thay đổi | Bước |
|---|---|---|
| `GET /emergency-checklist` | Mỗi phần tử `items[]` thêm `sources: SourceRef[]` | 4a |
| `POST /scam-checks/message` | `data` thêm `advice: string`, `categories: string[]`, `guidance: string[]`, `sources: SourceRef[]`. Thời gian trả lời tăng lên khoảng 5-10 giây | 3 |
| `POST /scam-checks/image` (mới, P1) | Public, giới hạn tần suất như kiểm tra tin nhắn. Multipart, một trường `file` (PNG hoặc JPEG, tối đa 5 MiB). `data` giống `POST /scam-checks/message` | 3 |
| `POST /cases/{id}/processing` | Hình dạng không đổi. Có thể mất 30 giây tới 3 phút. AI lỗi hoặc hết trần tiền thì trả `503 MODEL_UNAVAILABLE`, như hiện nay | 1 |
| `GET /cases/{id}/review` | `data` thêm `notes: {evidence_id: uuid, message: string}[]`, ví dụ cảnh báo bill giả | 1b |
| `GET /cases/{id}/action-items`, `PATCH /cases/{id}/action-items/{item_id}` | Mỗi việc thêm `sources: SourceRef[]`. `due_at` có giá trị với việc gấp. `priority` từ 80 là "Làm ngay", 50-79 là "Trong hôm nay", dưới 50 là "Khi có thời gian". `rule_code` là id ổn định như `call_bank_hotline:VCB` | 4b |
| `PUT /cases/{id}/narrative` (mới, P1) | Case token. Body `{"content": string}` (1-5.000 ký tự). Lưu thành trường đã xác nhận `incident.summary`. Nếu vụ đã `ready`, lập lại kế hoạch và trả `{"items": ActionItem[], "events": string[]}`; nếu chưa, trả `{"items": [], "events": []}`. Vụ `closed` trả `409 INVALID_CASE_STATE` | 6 |
| `POST /cases/{id}/documents`, `GET .../content` | Hình dạng không đổi. Nội dung PDF `statement` và `trace_request` theo mẫu thật | 7 |

`SourceRef` có 5 trường, đều là chuỗi:

```json
{
  "org": "Công an TP.HCM (theo Tuổi Trẻ)",
  "label": "Công an TP.HCM",
  "title": "Khi nghi ngờ bị lừa đảo, trong 30 phút đầu người dân cần làm gì?",
  "url": "https://tuoitre.vn/...",
  "published": "09/10/2026"
}
```

- `label`: tên ngắn để hiện trên màn hình.
- `org`: tên đầy đủ kèm báo đăng.
- `published`: dạng `dd/mm/yyyy`, có thể rỗng.

Các giá trị `categories`:
- `withdrawal_fee`: đòi phí để rút tiền.
- `recovery_service`: hứa lấy lại tiền.
- `refund_other_account`: báo chuyển nhầm, đòi hoàn sang tài khoản khác.
- `impersonation`: giả người khác.
- `otp_or_credentials`: đòi mã OTP, mật khẩu.
- `phishing_link`: đường link giả.
- `fake_loan`: cho vay giả.
- `prize`: trúng thưởng giả.
- `task_or_job`: việc làm, nhiệm vụ cần đặt cọc.
- `investment`: mời đầu tư.
- `shopping`: mua bán, đặt cọc.
- `other`: kiểu khác. C không hiện nhãn cho giá trị này.

Nhãn tiếng Việt nằm trong `CATEGORY_TEXT` ở bước 3.
