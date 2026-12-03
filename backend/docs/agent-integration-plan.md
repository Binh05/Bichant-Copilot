# Kế hoạch nối thư viện agent vào backend

Lập lúc 11:30 ngày 03/12/2026 (+07) trên nhánh `feat/hackathon-runnable-backend` (`5a50ced`). Hạn nộp 23:59 cùng ngày.

**Trạng thái 14:10 ngày 03/12:** đã làm T0 đến T13 trong backend, không sửa `agent/`. Bản tóm tắt cho A và C: [agent-integration-summary.md](agent-integration-summary.md). Khác kế hoạch ban đầu: D2 đổi thành không dùng luật của B (xem mục 4); kiểm tra tin nhắn và lời kể có trường báo khi model không trả lời được (`checked_by`, `planned_by`) kèm log cảnh báo; chuyển dự phòng giữa nhiều nhà cung cấp model để phía thư viện (A) làm. `uv run pytest -q`: 1393 passed, 5 skipped.

Nguồn: `agent/docs/integration-backend.md` (hướng dẫn của A), `agent/contract/README.md`, mã trong `agent/src/giovang_agent` và mã backend hiện tại. Thư mục `backend/` không đổi so với commit `62ad764` mà hướng dẫn của A bám theo, nên tên file và hàm trong hướng dẫn vẫn đúng. Mục 3 ghi các chỗ hướng dẫn đó vướng luật hoặc test của B. Khi mâu thuẫn, làm theo `.kiro/steering/project-rules.md` và mục 3.

## 1. Thư mục `agent/`

`giovang_agent` là thư viện Python (bố cục `src/`, setuptools, Python 3.11 trở lên), phụ thuộc pydantic 2, boto3 và pillow. Pillow là gói mới với backend. Thư viện không đọc hay ghi DB, không mở service, không dùng hàng đợi. Backend gọi như hàm trong cùng tiến trình. Mọi hàm là code đồng bộ và gọi HTTP chặn.

| Module | Việc | Gọi model |
|---|---|---|
| `reader` | Đọc mọi ảnh (và văn bản dán) của vụ trong một lần gọi, trả `CaseReading`: giao dịch nằm ở ảnh nào, vai trò (`scam_transfer`, `bait_received`, `unrelated`, `duplicate`, `unclear`), chỗ không chắc. Ảnh thu về 1568 px, xóa EXIF. Nhận PNG tối đa 16 MP, JPEG tối đa 64 MP | Có |
| `narrative` | Lời kể thành `NarrativeFacts`, chỉ gồm enum | Có |
| `orchestrator` | Một agent, tối đa 8 bước, công cụ chỉ sửa trạng thái vụ trong bộ nhớ. Hàm `advance(state, event)` và `prepare_documents(state)` | Có |
| `checker` | `check_message(client, text=... hoặc image=...)`: LLM cộng 4 luật sàn. Không ném lỗi model, tự rơi về luật | Có |
| `tools` | Code thuần: kiểm đầu ra bộ đọc, gộp trùng, tiền, dòng thời gian, kế hoạch (4 việc bắt buộc, hạn theo giờ vàng 30 phút), luật sàn, điểm khẩn, đơn trình báo, đơn tra soát Mẫu 08/TKTC, số tiền bằng chữ | Không |
| `knowledge.py` | Các mục khuyên `K-xx`, mỗi mục có nguồn (Ngân hàng Nhà nước, công an, ngân hàng) | Không |
| `policy` | Chặn con số lạ và lỗi chính tả trong văn bản model viết | Không |
| `cluster` | Gom cụm, tóm tắt cụm cho bàn điều tra (F-11, F-12) | Phần tóm tắt |
| `llm` | Client OpenAI Responses (mặc định `gpt-6.1-terra`, `store: false`, read timeout 180 giây), DeepInfra, Bedrock. `default_client()`. `Budget`: trần USD mỗi ngày và 40 lần gọi mỗi vụ mỗi ngày, ghi sổ JSONL dùng chung giữa các tiến trình. `FakeClient` để test không gọi mạng | |

Số đo của A với Terra: kiểm tra một tin khoảng 0,0017 USD và 7,5 giây; đọc một vụ 1-3 ảnh khoảng 0,009 USD và 14 giây; agent trọn vụ khoảng 0,013 USD và 32 giây.

Gửi cho OpenAI: ảnh chứng cứ đã thu nhỏ, văn bản dán, lời kể, tin cần kiểm tra. Thông tin form của nạn nhân không gửi; code chèn vào đơn sau khi model viết xong.

`agent/contract/README.md` còn nhắc SSE, `on_event` và "tạo client một lần khi khởi động". Các ý này cũ và trái luật 3 của B. Làm theo `integration-backend.md`: không SSE, tạo client cho mỗi lần gọi.

### Đã chạy thử, không gọi mạng

Chạy bản sao thư viện trong môi trường tạm (`uv run --no-project --with`), không sửa repo:

- `build_plan([], now)` trả `stop_transfers`, `call_bank_hotline:unknown`, `keep_evidence`, `report_police`. Việc nào cũng có nguồn. Kịch bản `wrong_transfer` lấy nguồn Công an TP Hà Nội và Cục Cảnh sát hình sự.
- Dữ liệu giống ca chị Lan (chuyển cuối 14:48, `now` 15:00): 4 việc đều mức 1, hạn 15:18, id `call_bank_hotline:VCB`.
- Thêm một dòng `unrelated` có nghi ngờ `claimed_receipt`: kế hoạch có thêm `check_real_balance`.
- `prepare_documents(state, client=None)` trả đơn trình báo và đơn tra soát VCB. `missing` liệt kê CCCD, ngày sinh, số tài khoản thụ hưởng còn thiếu.
- `read_case` với `FakeClient`: biên lai trong ảnh chat thành `unrelated` kèm `claimed_receipt`; ảnh hỏng thành cảnh báo `image:<id>:unreadable`, không ném lỗi.
- Luật sàn khi không có model: kết quả ở mục 3, dòng 7.

## 2. Backend hiện tại

- `uv run pytest -q`: 1287 passed, 5 skipped, 82 giây. `uv run ruff check .`: 1 lỗi có sẵn ở `scripts/init_db.py` (I001).
- Đọc ảnh: `processing.py` đọc tuần tự từng ảnh qua `VisionPort.read(image, mime)`, `VisionReader` và provider `openai_compatible`. Văn bản dán chỉ lấy số điện thoại và link bằng regex.
- Gộp giao dịch trùng theo bộ `(direction, amount_vnd, occurred_at, transaction_code)`.
- Kế hoạch: tối đa 6 việc viết cứng trong `domain/action_plan.py`, không có nguồn, `due_at` luôn rỗng. Chạy trong transaction của `confirm_case`.
- Checklist và kiểm tra tin nhắn: regex trong `safety/rules.py`, không có nguồn.
- PDF: 3 loại, bố cục tự viết. Renderer chỉ căn trái.
- `app/agent/*` rỗng và test bắt buộc giữ rỗng. Không đặt code nối thư viện ở đây.
- `backend/Dockerfile`, `docker-compose.yml`, `.env.example` ở gốc và `.github/workflows/deploy.yml` đều rỗng. Chưa có `.dockerignore`.
- Pool DB 5 kết nối cộng 5 overflow. `confirm_case` và `create_documents` khóa dòng vụ (`open_case` mặc định `lock=True`) suốt transaction.

## 3. Chỗ hướng dẫn của A vướng luật hoặc test của B

| # | Hướng dẫn của A | Vướng ở đâu | Cách làm |
|---|---|---|---|
| 1 | Bước 4b: viết lại `casework/domain/action_plan.py`, import `giovang_agent` | `test_domain_is_pure_python` chỉ cho domain import thư viện chuẩn | Domain chỉ giữ `ActionDraft` và `SourceRefValue` (dataclass thuần). Gọi thư viện trong adapter `casework/infrastructure/agent_plan.py`, sau port `ActionPlanner` trong `application/ports.py`, nối ở `composition.py` |
| 2 | Bước 6.4: `sync_action_plan` gọi `agent_plan` (gọi model) khi xác nhận vụ | `confirm_case` chạy trọn trong một transaction khóa dòng vụ. Gọi model 10-30 giây trong đó giữ khóa và giữ một trong 10 kết nối DB | `confirm` chỉ dùng `build_plan` (code thuần). Lập lại kế hoạch bằng AI chỉ ở `PUT /narrative`, theo hai transaction như `process_case` |
| 3 | Bước 7: `prepare_documents(..., client=default_client())` trong `create_documents` | Cùng vấn đề transaction như dòng 2. Luật 7: chỉ dữ liệu người dùng đã xác nhận vào PDF, mà đoạn diễn biến AI viết thì người dùng chưa xem | Gọi với `client=None` (code thuần, chạy được trong transaction hiện có). Mục diễn biến lấy lời kể người dùng đã xác nhận (`incident.summary`), không có thì dùng câu mẫu |
| 4 | Bước 3, 4a: `safety` dùng thư viện, thêm endpoint ảnh | `test_safety_boundaries` cấm `app.platform`, chỉ cho `app.core.responses` và `app.core.rate_limit`, và kiểm mã checklist cũ | Sửa test có chủ đích: chỉ `service.py` được import `giovang_agent` và `app.platform.llm.runner`; thêm `app.core.exceptions` khi làm endpoint ảnh; thêm test chứng minh checklist không tạo client |
| 5 | Bước 6: endpoint mới `PUT /cases/{id}/narrative` | `test_routes_match_the_documented_contract_exactly` | Thêm route vào `CONTRACT_ROUTES` và `docs/api/casework-api.md` |
| 6 | Bước 4b, 1b: cột `sources`, nơi lưu ghi chú bill giả | Hai test so cột model với `schema.sql` | Migration 003, `schema.sql` và cột model merge cùng một lần |
| 7 | Bước 3: thay toàn bộ luật của B bằng `check_message` | Khi không có model (thiếu khóa, lỗi mạng, hết trần tiền), luật sàn của thư viện bắt ít hơn luật của B. Bộ `messages_holdout2` (50 tin nguy hiểm): thư viện bắt 0, luật B bắt 7; tin thường bị nâng lên nguy hiểm: thư viện 2/50, luật B 3/50. Tin mẫu của A "Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé": thư viện ra `low`, luật B ra `high` | Giữ `rules.detect_patterns` của B làm sàn thứ hai khi `verdict.source == "rules"` (model không chạy). Khi model chạy, giữ nguyên kết quả của thư viện, đúng với số đo của A |
| 8 | Bước 6: response có `events` | Luật 3 cấm khái niệm event; reviewer dễ bắt | Đặt tên `activity: string[]` và báo C |
| 9 | Bước 1b: câu ghi chú tiếng Việt dựng trong `platform` | `platform` không chứa nghiệp vụ | Platform trả ghi chú có cấu trúc `{evidence_id, kind: "claimed_receipt", amount_vnd}`. Casework dựng câu hiển thị |
| 10 | Bước 4b: "Kiểm tra số dư" khi có bill giả | `agent_transactions` không mang `reader_doubts`, nên `check_real_balance` không bao giờ xuất hiện | Vụ có ghi chú `claimed_receipt` thì adapter thêm một dòng đánh dấu (`role=unrelated`, nghi ngờ `claimed_receipt`) trước khi gọi `build_plan`. Đã thử: ra `check_real_balance` |
| 11 | Bước 7: `pdf_document(text)` lấy dòng đầu làm tiêu đề | Dòng đầu của `report_text` là quốc hiệu, không phải "ĐƠN TRÌNH BÁO". Renderer không căn giữa được | Dựng `PdfDocument` từ trường của `PoliceReport` và `DisputeForm`. Căn giữa quốc hiệu và chỗ ký là việc tùy chọn ở renderer |
| 12 | Quy tắc 1: `await asyncio.to_thread(...)` | `LocalFileStorage` và renderer PDF cũng dùng pool luồng mặc định (min(32, số CPU + 4)). Máy 2 CPU có 6 luồng; vài lần đọc ảnh 30-120 giây chiếm hết thì upload và tải file đứng | Chạy lời gọi thư viện trên một `ThreadPoolExecutor` riêng có giới hạn, trong `app/platform/llm/runner.py`. Dùng `contextvars.copy_context().run` để log trong luồng vẫn có `request_id` |
| 13 | `VISION_TIMEOUT_SECONDS=90` | Read timeout của client OpenAI trong thư viện là 180 giây. `asyncio.timeout` không dừng được luồng: luồng chạy tiếp và vẫn tốn tiền | `VISION_TIMEOUT_SECONDS=120` (trần của `Settings`) cho lô 10 ảnh. Nên tạo client với read timeout nhỏ hơn timeout của B |
| 14 | Bước 1b: chỉ gửi các ảnh đang chờ | Tải ảnh nhiều lần thì bộ đọc mất bối cảnh ảnh cũ (bill giả gửi riêng, lãi mồi, sao kê lặp biên lai) | Gửi cả ảnh đã xử lý làm bối cảnh (tối đa 10 ảnh). Chỉ tạo giao dịch có ít nhất một nguồn là ảnh mới, gán cho ảnh mới đầu tiên. Bước 2 chặn bản trùng với giao dịch đã có |
| 15 | Bước 2: gộp khi lệch tối đa 2 phút và một bên không có mã | Hai dòng cùng số tiền trên cùng một sao kê bị gộp thành một. B không có cách thêm giao dịch bằng tay nên người dùng không sửa được | Chỉ gộp hai dòng đến từ hai chứng cứ khác nhau |
| 16 | Test dùng `default_budget()` | Test sẽ ghi vào `agent/.usage/usage.jsonl`, sổ chi tiêu thật của máy dev | `backend/conftest.py` đặt `GIOVANG_USAGE_LOG` vào thư mục tạm, xóa khóa API khỏi môi trường test, gọi `reset_default_budget()` |
| 17 | Kiểm ảnh | B nhận PNG tới 40 MP, thư viện bỏ PNG trên 16 MP | Ảnh thư viện báo `unreadable` thành `FAILED` có mã lỗi. Có thể hạ trần PNG của B về 16 MP |

## 4. Quyết định cần chốt

| # | Câu hỏi | Đề xuất |
|---|---|---|
| D1 | Xóa provider `openai_compatible` sau khi chuyển sang đọc cả lô? | Xóa sau T4. Thư viện đã chọn được OpenAI hoặc DeepInfra qua `GIOVANG_*_MODEL`. Giữ lại thì phải viết lớp đổi lô thành từng ảnh |
| D2 | Sàn của B cho kiểm tra tin nhắn khi model không chạy | Đã chốt: không dùng. Kết quả lấy nguyên từ thư viện; backend chỉ thêm `checked_by` và log cảnh báo khi thư viện rơi về luật sàn của nó |
| D3 | Gọi AI trong `confirm` khi đã có lời kể | Không. C đặt ô lời kể ở màn việc cần làm, sau khi xác nhận |
| D4 | Mục diễn biến của đơn trình báo | Lời kể người dùng đã xác nhận, không có thì câu mẫu. Đoạn AI viết chỉ làm khi có bước xem và xác nhận |
| D5 | Tên trường danh sách "AI đã làm gì" | `activity` |
| D6 | Chống tiêu hết trần tiền qua endpoint công khai | Trần và sổ chi tiêu riêng cho kiểm tra tin nhắn. Giới hạn tần suất cho `processing`, `narrative`, `scam-checks/*` |
| D7 | Một ảnh đọc không được trong lô | Ảnh đó `FAILED`, các ảnh khác vẫn được ghi, response thêm `failed_evidence_count`. Hiện tại một ảnh lỗi làm hỏng cả request |
| D8 | Đổi test ranh giới của `safety` | Đồng ý. T6 cần |

## 5. Task

DoD chung cho mọi task, theo mục 9 của `project-rules.md`: response thành công và lỗi đúng envelope; lỗi đi qua pipeline chung; không event hay queue; không import chéo feature trái luật; case token và ownership đúng; bất biến nằm trong transaction của use case; lời gọi model nằm ngoài transaction DB; không comment hay docstring; test có happy path, validation, lỗi nghiệp vụ và lỗi không dự kiến; log không có PII hay khóa; đã chạy lệnh kiểm và ghi kết quả. Test không gọi mạng: phần gọi model dùng `giovang_agent.llm.FakeClient` hoặc fake ở port.

### T0. Cài thư viện, runner, cách ly test

- Worker: integration-worker. P0. Khoảng 40 phút.
- F/US: nền cho F-01, F-03, F-05 đến F-08.
- Owned paths: `backend/pyproject.toml`, `backend/uv.lock`, `backend/.env.example`, `backend/conftest.py` (mới), `backend/app/platform/llm/runner.py` (mới), `backend/app/core/config.py`, `backend/README.MD`.
- No-touch: `agent/**`, `backend/app/features/**`.
- API dependency: không.
- Việc:
  1. `uv add --editable ../agent`. Lệnh thêm `giovang-agent`, `[tool.uv.sources]` và pillow.
  2. `runner.py`: `ThreadPoolExecutor` riêng (số luồng lấy từ `Settings`, mặc định 8), `async def run_blocking(fn, /, *args, **kwargs)` chạy qua `contextvars.copy_context().run`, `checker_budget()` cho D6 (trần lấy từ `Settings`, sổ riêng cạnh `GIOVANG_USAGE_LOG`).
  3. `.env.example`: `OPENAI_API_KEY`, `GIOVANG_MODEL_ID_GPT_6_1_TERRA=gpt-6.1-terra`, `GIOVANG_DAILY_BUDGET_USD=5`, `GIOVANG_MAX_CALLS_PER_CASE=40`, `GIOVANG_USAGE_LOG`, `VISION_PROVIDER=giovang`, `VISION_TIMEOUT_SECONDS=120`.
  4. `backend/conftest.py`: fixture autouse đặt `GIOVANG_USAGE_LOG` vào `tmp_path`, xóa `OPENAI_API_KEY` và `DEEPINFRA_API_KEY`, gọi `reset_default_budget()` trước và sau mỗi test.
  5. README: chạy bằng `uv run --env-file .env uvicorn app.main:app ...`, vì thư viện đọc `os.environ` còn `Settings` không đưa `.env` vào đó.
- Acceptance: `uv run python -c "import giovang_agent"` chạy; `run_blocking` giữ `request_id`; toàn bộ test vẫn xanh; chạy test xong không có `agent/.usage`.
- Test bắt buộc: test cho `run_blocking` (kết quả, lỗi được ném lại, context giữ nguyên); `uv run pytest -q`.

### T1. Platform: đọc cả vụ qua thư viện

- Worker: integration-worker. P0. Khoảng 2 giờ. Sau T0.
- F/US: F-03, F-02.
- Owned paths: `app/platform/llm/giovang.py` (mới), `app/platform/llm/client.py`, `app/platform/llm/schemas.py`, `tests/test_platform_giovang_vision.py` (mới), `tests/test_platform_vision.py`, `tests/test_integration_vision_provider.py`.
- No-touch: `app/features/**`, `agent/**`.
- API dependency: `giovang_agent.reader.read_case`, `tools.to_case_records`, `llm.default_client`, `llm.default_budget`.
- Hợp đồng cho casework (T4):
  - `VisionImage(evidence_id: str, data: bytes, mime_type: str)`.
  - `VisionNote(evidence_id: str, kind: Literal["claimed_receipt"], amount_vnd: int | None)`.
  - `VisionCaseReading(items: dict[str, VisionExtraction], notes: list[VisionNote], unreadable: list[str])`.
  - `VisionReader.read_case(case_id: str, images: Sequence[VisionImage], new_ids: frozenset[str]) -> VisionCaseReading`. Kiểm magic bytes, 5 MiB, tối đa 10 ảnh; áp timeout; timeout và `VisionProviderError` thành 503 `MODEL_UNAVAILABLE`; đầu ra sai khuôn thành 422 `FIELD_VALUE_INVALID`.
- Luật đổi dữ liệu trong `giovang.py`:
  - Trường như bảng ở mục 4 của A: `out`/`in` thành `outgoing`/`incoming`, độ tin cậy 0,9/0,6/0,3, `OTHER` thành rỗng, liên hệ `phone`/`link` thành `contact.phone`/`contact.url`.
  - Bỏ dòng `unrelated`, `duplicate`, dòng không có số tiền hoặc chiều tiền.
  - Biên lai trong chat (`claimed_receipt`) thành `VisionNote`, không thành giao dịch. Ghi chú được trả cho mọi ảnh trong lô, kể cả ảnh cũ.
  - Giao dịch không có nguồn nào thuộc `new_ids` bị bỏ. Giao dịch còn lại gán cho nguồn đầu tiên thuộc `new_ids`. Liên hệ chỉ lấy khi ảnh nguồn thuộc `new_ids`.
  - Cảnh báo `image:<id>:unreadable` thành `unreadable`.
- `extract()` một ảnh của provider hiện có gọi lô một ảnh, để `processing.py` hiện tại chạy được với AI ngay (thay bước 1a của A, không viết code riêng). Gỡ sau T4 theo D1.
- Mọi lời gọi thư viện đi qua `runner.run_blocking`. Client tạo cho mỗi lần gọi qua một factory tiêm được (test truyền `FakeClient`). Mọi `LLMError`, gồm `LLMConfigError` khi thiếu khóa và `BudgetExceeded`, thành `VisionProviderError`.
- `build_vision_provider`: `VISION_PROVIDER=giovang` trả `GioVangVisionProvider`.
- Acceptance: test offline bằng `FakeClient` cho (a) lô kiểu ca chị Lan ra đúng giao dịch, chiều tiền, ảnh nguồn; (b) bill giả thành ghi chú, không thành giao dịch; (c) `unrelated` và `duplicate` bị bỏ; (d) ảnh hỏng nằm trong `unreadable`; (e) giao dịch chỉ nằm trên ảnh cũ bị bỏ; (f) thiếu khóa, hết trần, timeout đều ra 503; (g) log không chứa số tài khoản, số điện thoại hay nội dung model trả.
- Lệnh: `uv run pytest tests/test_platform_vision.py tests/test_platform_giovang_vision.py tests/test_integration_vision_provider.py -q`.

### T2. Casework: khóa trùng giao dịch

- Worker: feature-worker casework. P0. Khoảng 30 phút. Sau T0, chạy song song với T1.
- F/US: F-05.
- Owned paths: `app/features/casework/domain/duplicates.py` (mới), `app/features/casework/application/processing.py`, `app/features/casework/tests/test_casework_processing.py`, `app/features/casework/tests/test_casework_domain.py`.
- No-touch: `app/platform/**`, feature khác.
- API dependency: không.
- Luật: cùng chiều, cùng số tiền, lệch giờ tối đa 2 phút, mã giống nhau hoặc một bên không có mã, và hai dòng thuộc hai chứng cứ khác nhau. So với giao dịch đã có trong vụ và với giao dịch vừa nhận trong cùng lần xử lý.
- Acceptance: biên lai có mã cộng dòng sao kê không mã lệch 1 phút ra 1 giao dịch; hai dòng cùng tiền trên một sao kê ra 2; hai biên lai khác mã ra 2.
- Test bắt buộc: test domain cho từng nhánh của `same_transaction`; test xử lý hai ảnh cùng một lần chuyển.

### T3. Migration 003 và cột model

- Worker: integration-worker cho SQL, feature-worker casework cho cột model. P0. Khoảng 30 phút. Sau T0. Hai phần merge cùng nhau vì test so cột model với `schema.sql`.
- F/US: F-03, F-07.
- Owned paths: `alembic/upgrades/003_agent_integration.sql`, `alembic/upgrades/003_agent_integration.down.sql`, `alembic/schema.sql`, `tests/test_integration_schema.py`; phía casework: `infrastructure/models/action_items.py`, `infrastructure/models/evidence.py`.
- No-touch: bảng của `risk_registry`.
- SQL:

```sql
ALTER TABLE action_items ADD COLUMN IF NOT EXISTS sources JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE evidence ADD COLUMN IF NOT EXISTS reader_notes JSONB NOT NULL DEFAULT '[]'::jsonb;
```

- Acceptance: chạy được trên DB mới (`schema.sql` rồi 002, 003) và DB đang có; file down xóa đúng hai cột; test schema và test ranh giới casework xanh.

### T4. Casework: xử lý cả lô và ghi chú bill giả

- Worker: feature-worker casework. P0. Khoảng 2 giờ 30 phút. Sau T1, T2, T3.
- F/US: F-02, F-03.
- Owned paths: `application/ports.py`, `application/processing.py`, `application/extraction_mapping.py`, `application/review.py`, `application/views.py`, `application/mapping.py`, `domain/records.py`, `domain/reader_notes.py` (mới), `infrastructure/repositories/evidence.py`, `web/schemas/review.py`, `web/schemas/evidence.py`, `tests/fakes.py`, `tests/support.py` và test casework liên quan.
- No-touch: `app/platform/**`, `tests/acceptance_support.py` (T12).
- API dependency: `VisionReader.read_case` của T1.
- Luồng:
  1. Transaction 1, không khóa: ảnh đang chờ là đích, ảnh đã `PROCESSED` là bối cảnh.
  2. Ngoài transaction: đọc file của cả hai nhóm (tối đa 10), gọi `runtime.vision.read_case(...)` một lần. Văn bản dán vẫn dùng `from_text`.
  3. Transaction 2, khóa vụ: kiểm ảnh chưa đổi như hiện nay; ghi giao dịch và trường cho ảnh đích qua `from_vision` và luật T2; ảnh trong `unreadable` thành `FAILED` với `UNSUPPORTED_MEDIA_TYPE` (D7); ghi chú vào `evidence.reader_notes`.
  4. `retry_evidence` dùng cùng đường, đích là ảnh đang lỗi.
- `VisionPort` chỉ còn `read_case`. `ProcessingResult` thêm `failed_evidence_count`. `GET /review` thêm `notes: [{evidence_id, kind, message}]`. Câu hiển thị nằm ở `domain/reader_notes.py`, ví dụ "Ảnh biên lai 12.000.000 đ trong tin nhắn có thể là bill giả, chưa tính vào thiệt hại."
- Acceptance: (a) mỗi `POST /processing` gọi `read_case` đúng một lần; (b) lúc gọi model không có transaction mở; (c) bill giả không thành giao dịch và có ghi chú trong `GET /review`; (d) tải thêm ảnh: ảnh cũ được gửi làm bối cảnh, giao dịch cũ không bị tạo lại; (e) ảnh đọc không được thành `FAILED` có `error_code`, ảnh khác `PROCESSED`; (f) model lỗi trả 503 và không ghi gì.
- Test bắt buộc: các ý (a) đến (f), validation `notes` trong schema, lỗi lạ trong `read_case` ra 500 qua handler chung.

### T5. Casework: việc cần làm có nguồn và có hạn

- Worker: feature-worker casework. P0. Khoảng 1 giờ 30 phút. Sau T3, có thể làm trước T4 khi T1 chưa xong.
- F/US: F-07.
- Owned paths: `domain/action_plan.py`, `domain/records.py`, `application/ports.py`, `application/runtime.py`, `application/composition.py`, `application/derived_data.py`, `application/views.py`, `application/mapping.py`, `infrastructure/agent_plan.py` (mới), `infrastructure/repositories/action_items.py`, `web/schemas/action_items.py`, `web/schemas/common.py`, `tests/fakes.py` và test casework liên quan.
- No-touch: `app/platform/**`, feature khác.
- API dependency: `giovang_agent.tools.build_plan`, `schemas.BANK_NAMES`, `schemas.Bank`, `schemas.Transaction`.
- Việc:
  - `domain/action_plan.py` chỉ còn `ActionDraft(rule_code, title, instructions, priority, due_at, sources)` và `SourceRefValue(org, label, title, url, published)`.
  - Port `ActionPlanner.default_plan(transactions, *, claimed_receipt: bool, now) -> list[ActionDraft]`. Adapter đổi giao dịch đã xác nhận sang kiểu của thư viện (chiều tiền, số tiền, giờ, `own_bank` qua `agent_bank`, vai trò theo chiều), thêm dòng đánh dấu khi có ghi chú `claimed_receipt` (mục 3 dòng 10), gọi `build_plan`. Hàm này là code thuần nên an toàn trong transaction của `confirm`.
  - `priority`: mức 1 là 90 trừ thứ tự (không dưới 80), mức 2 là 60 trừ thứ tự (không dưới 50), mức 3 là 30 trừ thứ tự (không dưới 0).
  - `sync_action_plan` ghi `due_at` và `sources`; đồng bộ theo `rule_code` như cũ.
  - API: `ActionItemSchema.sources: list[SourceRefSchema]`.
- Acceptance: ca chị Lan sau xác nhận có `call_bank_hotline:VCB` "Gọi tổng đài Vietcombank", nội dung ghi thiệt hại đã xác nhận; đủ 4 việc bắt buộc, việc nào cũng có ít nhất một nguồn; việc mức 1 có `due_at` bằng lần chuyển cuối cộng 30 phút khi còn giờ vàng; có ghi chú bill giả thì có `check_real_balance`; việc đã làm được giữ khi đồng bộ lại; `confirm` không gọi model.
- Test bắt buộc: các ý trên; giao dịch chưa xác nhận không vào kế hoạch; tên ngân hàng lạ thành "ngân hàng của bạn".

### T6. Safety: checklist có nguồn, kiểm tra tin nhắn bằng AI

- Worker: feature-worker safety. P0. Khoảng 2 giờ. Sau T0, chạy song song với T1 đến T5.
- F/US: F-01, F-08, US-08.
- Owned paths: `app/features/safety/schemas.py`, `service.py`, `rules.py`, `api.py`, `router.py`, `app/features/safety/tests/*`.
- No-touch: `app/interfaces/mcp/**` (T8), `tests/test_acceptance_safety.py` (T12).
- API dependency: `giovang_agent.checker.check_message`, `MISTAKEN_TRANSFER_GUIDANCE`, `MISTAKEN_TRANSFER_CARDS`, `knowledge.source_refs`, `tools.build_plan`, `app.platform.llm.runner`.
- Việc:
  - Checklist theo bước 4a của A. Không tạo client, không đụng DB.
  - `check_message` thành `async`, chạy thư viện qua `runner.run_blocking` với `checker_budget()`. Ánh xạ kết quả theo bước 3 của A. Thêm `advice`, `categories`, `guidance`, `sources`, đều có mặc định.
  - `checked_by = "rules"` khi `verdict.source == "rules"` (model không trả lời được), kèm một dòng log cảnh báo không có nội dung tin (D2). Xóa luật regex và checklist cũ trong `rules.py`.
  - `api.py` và `router.py` dùng `await`.
  - Sửa `test_safety_boundaries.py` theo D8.
- Acceptance: checklist 4 việc có nguồn; `wrong_transfer` 4 bước, nguồn Công an TP Hà Nội và Cục Cảnh sát hình sự; với `FakeClient`, 3 tin mẫu ở mục 12 của A ra đúng mức; không có model, "Em chuyển nhầm 2 triệu..." ra `high`, "Chiều nay đi ăn không?" ra `low`; checklist vẫn chạy khi `default_client` bị thay bằng hàm ném lỗi; lỗi lạ ra 500 `INTERNAL_SERVER_ERROR`.

### T7. Casework: `PUT /cases/{id}/narrative`

- Worker: feature-worker casework. P1. Khoảng 1 giờ 30 phút. Sau T5 và T4.
- F/US: F-07 (nghe kể), F-06.
- Owned paths: `application/narrative.py` (mới), `application/ports.py`, `infrastructure/agent_plan.py`, `web/router.py`, `web/schemas/narrative.py` (mới), `tests/test_casework_boundaries.py`, test mới.
- No-touch: `app/platform/**`.
- API dependency: `giovang_agent.orchestrator.advance` với `{"type": "narrative_submitted"}`, `llm.default_client`.
- Luồng:
  1. Transaction 1, khóa vụ: lưu `incident.summary` thành trường đã xác nhận, bác giá trị cũ như `answer_question`. Vụ `ready` thì chụp danh sách giao dịch đã xác nhận (id, version). Commit.
  2. Ngoài transaction: `ActionPlanner.narrative_plan(...)` gọi `advance` qua `runner.run_blocking`. Bỏ qua `new_questions`.
  3. Transaction 2, khóa vụ: vụ vẫn `ready` và danh sách không đổi thì đồng bộ việc như T5; đổi thì trả 409 `STALE_RESOURCE`.
- API: body `{"content": string}` 1-5.000 ký tự; case token; `limit_public("casework:narrative")`; trả `{"items": ActionItem[], "activity": string[]}`; chưa `ready` trả hai danh sách rỗng; `closed` trả 409 `INVALID_CASE_STATE`. Không log lời kể.
- Acceptance: kịch bản `FakeClient` giả công an có thêm việc có nguồn; model lỗi vẫn 200 với kế hoạch mặc định; lúc gọi model không có transaction mở; gửi lần hai thay giá trị cũ.

### T8. MCP và composition root

- Worker: integration-worker. P0. Khoảng 30 phút. Sau T6.
- F/US: F-08 (adapter F-15).
- Owned paths: `app/interfaces/mcp/checks.py`, `app/main.py`, `tests/test_integration_mcp.py`, `tests/test_foundation_body_limit.py`.
- Việc: `run_message_check` dùng `await check_scam_message(...)` và bọc timeout từ 30 giây trở lên (hết giờ trả `SERVICE_UNAVAILABLE`). Khi làm T11: thêm luật giới hạn thân request khoảng 5,5 MiB cho `POST /scam-checks/image`, vì giới hạn mặc định là 256 KiB.
- Acceptance: công cụ MCP trả các trường mới; timeout có test.

### T9. Docker, chạy tới hết 11/12

- Worker: integration-worker. P0. Khoảng 45 phút. Sau T0.
- Owned paths: `/.dockerignore` (mới), `backend/Dockerfile`, `/docker-compose.yml`, `/.env.example`.
- Việc: theo mục 8 của A, thêm: chạy bằng user không phải root và tạo `/data` thuộc user đó; `GIOVANG_USAGE_LOG=/data/giovang/usage.jsonl`, `STORAGE_LOCAL_ROOT=/data/storage`, `PDF_FONT_PATH`; `VISION_PROVIDER=giovang`, `VISION_TIMEOUT_SECONDS=120`; nếu đứng sau reverse proxy thì `--proxy-headers --forwarded-allow-ips=<IP proxy>` để giới hạn tần suất theo IP người dùng chứ không theo IP proxy.
- Acceptance: `docker compose build` chạy; image không có file `.env`; `GET /health/live` trả 200; worker chạy một vòng không lỗi; khởi động lại container thì sổ chi tiêu còn.

### T10. Hồ sơ theo mẫu thật

- Worker: feature-worker casework. P1. Khoảng 1 giờ 30 phút. Sau T5.
- F/US: F-06, F-14.
- Owned paths: `application/documents.py`, `application/ports.py`, `infrastructure/agent_documents.py` (mới), `domain/snapshots.py`, test tài liệu.
- API dependency: `giovang_agent.tools.build_documents`, `report_text`, `dispute_text`, `schemas.CaseState`, `schemas.Victim`.
- Việc: `statement` và `trace_request` dựng từ `build_documents(state, statement=...)`, không gọi model (D4); mục diễn biến là lời kể đã xác nhận chia đoạn (tối đa 12 đoạn, mỗi đoạn 1.500 ký tự), không có thì câu mẫu; `Victim` lấy từ trường đã xác nhận, giá trị sai định dạng thành `None` để đơn in dòng chấm; `evidence_index` giữ của B; không có đơn tra soát khớp ngân hàng thì dùng `build_content` cũ; thêm `"layout": "giovang-v1"` vào snapshot để tài liệu cũ hiện `is_stale`.
- Tùy chọn cho integration-worker: renderer căn giữa quốc hiệu và chỗ ký.
- Acceptance: PDF đơn trình báo có quốc hiệu, kính gửi, bảng giao dịch, số tiền bằng chữ; mỗi ngân hàng một đơn tra soát; snapshot không có dữ liệu chưa xác nhận; tạo lại với cùng snapshot trả cùng tài liệu.

### T11. `POST /scam-checks/image`

- Worker: feature-worker safety. P1. Khoảng 1 giờ. Sau T6 và phần body limit của T8.
- F/US: F-08.
- Owned paths: file của `safety` và test.
- Việc: multipart một trường `file`; kiểm magic bytes PNG hoặc JPEG và 5 MiB; gọi `check_message(image=CaseImage(...))` qua runner; ảnh hỏng thành `AppException` 415 hoặc 422; cùng giới hạn tần suất với kiểm tra tin.
- Acceptance: ảnh đúng trả cùng khuôn `data` với kiểm tra tin; ảnh sai loại 415; ảnh quá lớn 413.

### T12. Acceptance và ca chị Lan

- Worker: test-worker. P0, làm dần theo từng task.
- Owned paths: `tests/acceptance_support.py`, `tests/test_acceptance_*.py`, `tests/e2e_lan_case.py`.
- Việc: sửa `ScriptedVision` sang `read_case`; sửa kỳ vọng theo T4, T5, T6; viết `tests/e2e_lan_case.py` offline: 6 ảnh, 4 giao dịch (chuyển 200.000 đ, 1.500.000 đ, 5.000.000 đ, nhận 260.000 đ), `POST /confirm` ra chuyển đi 6.700.000 đ, nhận về 260.000 đ, thiệt hại 6.440.000 đ, 4 việc bắt buộc có nguồn.
- Smoke với khóa OpenAI thật: 6 bước ở mục 12 của A, cộng "chuyển nhầm" khi bỏ khóa ra `high`. Ghi số tiền đã tốn từ sổ chi tiêu.

### T13. Tài liệu

- Worker: chủ của từng task cập nhật phần mình; integration-worker gom lại cuối ngày.
- Owned paths: `docs/api/casework-api.md`, `docs/api/README.md`, `docs/frontend-integration.md`, `docs/ai-integration.md`, `README.MD`, `README.md` ở gốc.
- Việc: các trường và endpoint ở mục 14 của A, với hai chỗ đổi: `activity` thay `events`, `notes` có thêm `kind`; `failed_evidence_count` (D7); thay phần provider `openai_compatible` trong `ai-integration.md` bằng `giovang`; README gốc ghi "AI: thư viện `agent/`, gọi trong cùng tiến trình".

## 6. Thứ tự và lịch hôm nay

```text
integration: T0 ─ T3 ─ T1 ─────────── T8 ─ T9 ─ T13
casework:         T2 ─ T3 ─ T5 ─── T4 ─────── T7 ─ (T10)
safety:           T6 ────────────────── (T11)
test:                         T12, chạy sau mỗi task xong
```

| Giờ | Việc |
|---|---|
| 11:45-12:30 | T0 |
| 12:30-14:30 | T1 (integration), T2 rồi T3 rồi T5 (casework), T6 (safety) |
| 14:30-17:00 | T4 (casework), T8 và T9 (integration), T12 sửa acceptance |
| 17:00 | Mốc P0: C nối các trường mới; chạy smoke với khóa thật |
| 17:00-19:00 | T7, rồi T10 và T11 nếu kịp |
| 19:00-19:30 | Khóa code, triển khai, chạy mục 7 |
| 19:30 trở đi | Quay video, nộp trước 23:00 |

Trễ ở mốc 17:00 thì bỏ T10 trước (hồ sơ hiện tại của B vẫn chạy), rồi T11. Giữ T7 vì đây là cảnh AI rõ nhất trong video.

## 7. Kiểm tra trước khi quay video

- `uv run pytest -q`: không test nào hỏng, số test lớn hơn 1287.
- `uv run ruff check .`: không thêm lỗi mới.
- Có khóa thật: ca chị Lan đủ 4 giao dịch và thiệt hại 6.440.000 đ; "Gọi tổng đài Vietcombank" có nguồn và hạn; bill giả có ghi chú; kiểm tra 3 tin mẫu của A.
- Bỏ khóa: `POST /processing` trả 503 `MODEL_UNAVAILABLE`; kiểm tra tin vẫn trả 200 với `checked_by = "rules"`; `PUT /narrative` trả 200 với `planned_by = "rules"`.
- Ảnh ca chị Lan ghi ngày 29/11/2026 nên với giờ thật mọi hạn đã quá. Cảnh "còn 18 phút" cần ảnh giao dịch mới chụp.

## 8. Để sau 03/12 và rủi ro còn lại

- B không có endpoint nhập giao dịch bằng tay. Khi model lỗi, `POST /processing` trả 503 và vụ không có giao dịch nào, nên yêu cầu R6 của A ("model lỗi thì nhập tay") chưa đạt ở B. Đề xuất `POST /cases/{id}/transactions`.
- Dòng bộ đọc gắn `unrelated` bị bỏ hẳn. Bộ đọc xếp sai thì người dùng không bật lại được.
- Văn bản dán vẫn dùng regex. Có thể gửi kèm bộ đọc (`CaseText`, tối đa 5 văn bản, mỗi văn bản 4.000 ký tự).
- Mã ngân hàng người dùng gõ (ví dụ "VIETCOMBANK") và mã của bộ đọc ("VCB") tạo hai dấu vân tay khác nhau cho cùng một tài khoản trong `risk_registry`. Nên chuẩn hóa về mã `Bank` của thư viện.
- Đơn tra soát in dòng chấm ở "Số tài khoản thụ hưởng" cho tới khi có cột `transactions.counterparty_account`.
- Câu hỏi bổ sung do agent chọn, tóm tắt cụm bằng AI, điểm khẩn của thư viện: để sau, theo mục 11 của A.
