# Tóm tắt: nối thư viện agent vào backend (cho A và C)

Phần nối nằm ở commit `0d0dc85` trên nhánh `feat/hackathon-runnable-backend` (03/12/2026). Thư mục `agent/` không bị sửa. Test chạy offline bằng `FakeClient`: 1393 passed, 5 skipped. Chưa chạy với khóa OpenAI thật, nên thời gian chờ dưới đây lấy theo số đo của A.

- Mục 1 cho C: API đổi gì, khác gì với `agent/docs/integration-frontend.md`.
- Mục 2 cho A: backend gọi thư viện ở đâu, dựa vào hành vi nào, khác gì với `agent/docs/integration-backend.md`.
- Mục 3 cho người deploy.

Chi tiết từng endpoint: [api/casework-api.md](api/casework-api.md) và [frontend-integration.md](frontend-integration.md). Chi tiết bộ đọc ảnh: [ai-integration.md](ai-integration.md).

## 1. Cho C

### 1.1 API đổi gì

| Endpoint | Thay đổi |
|---|---|
| `GET /emergency-checklist` | Mỗi việc có `sources`. Mã việc mới: `stop_transfers`, `call_bank_hotline`, `keep_evidence`, `report_police`; với `?scenario=wrong_transfer` là `WRONG_TRANSFER_1` tới `WRONG_TRANSFER_4`. Mã cũ như `STOP_FURTHER_PAYMENT` không còn |
| `POST /scam-checks/message` | Thêm `advice`, `categories`, `guidance`, `sources`, `checked_by`. `reasons` là nhãn ngắn của `categories`, ví dụ "Đòi nộp phí để rút tiền" |
| `POST /scam-checks/image` (mới) | Multipart, một trường `file` (PNG hoặc JPEG, tối đa 5 MiB). `data` cùng khuôn với kiểm tra tin. Lỗi: `413` ảnh quá lớn, `415` sai loại hoặc ảnh hỏng, `422` thiếu `file` |
| `POST /cases/{id}/processing` | Thêm `failed_evidence_count`. Mọi ảnh được đọc trong một lần gọi AI |
| `GET /cases/{id}/review` | Thêm `notes: [{evidence_id, kind, message}]`. Hiện chỉ có `kind = "claimed_receipt"`: ảnh biên lai trong tin nhắn có thể là bill giả, nên không thành giao dịch |
| `GET /cases/{id}/action-items` | Mỗi việc có `sources`; việc gấp có `due_at`. `rule_code` mới, ví dụ `call_bank_hotline:VCB` |
| `PUT /cases/{id}/narrative` (mới) | Body `{"content": "..."}`, 1-5.000 ký tự. Trả `{items, activity, planned_by}` |
| `POST /cases/{id}/documents` | Hình dạng không đổi. PDF theo mẫu đơn trình báo và Mẫu 08/TKTC. Đơn trình báo và đơn tra soát tạo trước bản này hiện `is_stale: true` |

Thời gian chờ:

| Endpoint | Thường mất | Backend dừng sau | Timeout phía client |
|---|---|---|---|
| `POST /processing` | 15-60 giây | 120 giây | 180 giây, như A ghi |
| `PUT /narrative` | 10-40 giây | 90 giây, trả kế hoạch mặc định | 100 giây |
| `POST /scam-checks/*` | 5-10 giây | Chưa có trần tổng (mục 4) | 90 giây |

### 1.2 Hai trường báo AI không chạy

- **`checked_by`** (kiểm tra tin nhắn và ảnh): `ai` hoặc `rules`. `rules` nghĩa là không gọi được AI, kết quả chỉ dựa trên 4 luật sàn của thư viện. Nên hiện câu "Chưa kiểm tra được bằng AI, kết quả chỉ dựa trên vài mẫu lừa đảo phổ biến."
- **`planned_by`** (lời kể): `ai`, `rules` hoặc `null`. `rules` nghĩa là AI không trả lời được và danh sách chỉ có các việc bắt buộc; cho người dùng gửi lại sau. `null` khi vụ chưa `ready`.

Không có AI, 4 tin mẫu ở mục 5 tài liệu của A ra kết quả khác. Đã chạy thử:

| Tin | Có AI (theo A) | Không có AI |
|---|---|---|
| Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé | Đáng ngờ hoặc nguy hiểm, có 4 bước | `low`, không có 4 bước |
| Chị cần nộp 12 triệu để rút tiền về tài khoản | Nguy hiểm | `high` |
| Bên em chuyên hỗ trợ lấy lại tiền bị lừa, phí 10% sau khi thu hồi | Nguy hiểm | `high` |
| Chiều nay đi ăn không? | Chưa thấy dấu hiệu | `low` |

Trước khi quay video, kiểm tra một tin và xem `checked_by` phải là `ai`.

### 1.3 Khác với `agent/docs/integration-frontend.md`

Tài liệu của A viết trước khi backend làm xong. Những chỗ sau đã đổi:

- **Mục 7, ghi chú của AI:** mỗi phần tử `notes` có thêm `kind`. Ảnh có ghi chú luôn nằm trong `source_images`.
- **Mục 8, "AI đã làm gì":** trường tên là `activity`, không phải `events`. Có thêm `planned_by`.
- **Mục 8, lời kể:** AI chỉ lập lại kế hoạch khi vụ `ready`. Lời kể gửi trước khi xác nhận chỉ được lưu, và xác nhận vụ không gọi AI; nếu đã gửi trước thì gửi lại sau khi vụ `ready`. `allowed_actions` chưa có mục cho lời kể, nên dựa vào `status = "ready"`.
- **Mục 9, hồ sơ:** mục "Diễn biến sự việc" là lời kể người dùng đã gửi, không do AI viết. Chưa có lời kể thì đơn dùng câu mẫu.
- **Mục 12, lỗi đọc ảnh:**
  - `200` với `failed_evidence_count > 0`: một số ảnh không đọc được, có `processing_status = "failed"` và `error_code = "UNSUPPORTED_MEDIA_TYPE"` trong `GET /evidence`; các ảnh khác vẫn được đọc. Nhắc người dùng chụp lại ảnh đó.
  - `422 FIELD_VALUE_INVALID`: AI trả sai khuôn, mọi ảnh của lần đọc đó chuyển `failed`. Dùng nút thử lại cho từng ảnh.
- **Lỗi mới của lời kể:** `409 STALE_RESOURCE` khi giao dịch bị sửa trong lúc AI đang lập kế hoạch (tải lại rồi gửi lại); `409 INVALID_CASE_STATE` khi vụ đã đóng.

## 2. Cho A

### 2.1 Chỗ gọi thư viện

| Việc | File backend | Hàm thư viện | Gọi model |
|---|---|---|---|
| Đọc ảnh | `app/platform/llm/giovang.py` | `reader.read_case`, `tools.to_case_records` | Có |
| Kiểm tra tin nhắn và ảnh | `app/features/safety/service.py` | `checker.check_message` | Có |
| Checklist | `app/features/safety/service.py` | `tools.build_plan([], now=...)`, `checker.MISTAKEN_TRANSFER_GUIDANCE`, `knowledge.source_refs` | Không |
| Kế hoạch khi xác nhận vụ | `app/features/casework/infrastructure/agent_plan.py` | `tools.build_plan` | Không |
| Lời kể | `agent_plan.py`, hàm `narrative_plan` | `orchestrator.advance` với `narrative_submitted` | Có |
| Hồ sơ PDF | `app/features/casework/infrastructure/agent_documents.py` | `tools.build_documents`, `report_text`, `dispute_text` | Không |

- Mọi lời gọi có model chạy qua `run_blocking` trong `app/platform/llm/runner.py`, trên pool luồng riêng (`AI_MAX_CONCURRENCY`, mặc định 8). Client được tạo mới cho mỗi lần gọi.
- Backend tự tạo client trong `runner.py`, hàm `model_client`: `RoutingClient(openai=OpenAIResponsesClient(read_timeout=<timeout của backend> - 5))`. DeepInfra và Bedrock trong `RoutingClient` dùng timeout mặc định của thư viện.
- Model lấy từ `config.model_for(...)`, tức các biến `GIOVANG_READER_MODEL`, `GIOVANG_AGENT_MODEL`, `GIOVANG_CHECKER_MODEL`.

**Khi làm gateway:** backend không gọi `llm.default_client()`, nên gateway đặt trong `default_client()` không có tác dụng với backend. Cho B một hàm tạo client nhận read timeout; B chỉ cần sửa `model_client` trong `runner.py`.

### 2.2 Hai sổ chi tiêu

| Sổ | Dùng cho | Trần mỗi ngày |
|---|---|---|
| `GIOVANG_USAGE_LOG` | Đọc ảnh, lời kể | `GIOVANG_DAILY_BUDGET_USD`; không đặt thì thư viện dùng 1 USD |
| `checker-usage.jsonl`, cùng thư mục với sổ trên | Kiểm tra tin nhắn và ảnh (endpoint công khai) | `SCAM_CHECK_DAILY_BUDGET_USD`, mặc định 1 USD |

Chi tối đa mỗi ngày là tổng hai trần. Trần 40 lần gọi mỗi vụ chỉ áp cho sổ thứ nhất.

### 2.3 Backend dựa vào các hành vi này của thư viện

Test của B chạy với code thật của thư viện nên bắt được một phần, không phải tất cả. Đổi các chỗ sau thì báo B:

- **Bộ đọc:** dòng có nghi ngờ `DoubtReason.CLAIMED_RECEIPT` thành ghi chú bill giả; dòng có vai trò `unrelated` hoặc `duplicate` bị bỏ; ảnh nguồn lấy từ `Transaction.source_image_ids` và `Contact.value.source_image_id`; cảnh báo ảnh hỏng có dạng `image:<id>:unreadable`.
- **Kiểm tra tin:** `ScamVerdict.source == "rules"` nghĩa là model không trả lời được. Ảnh hỏng ném `ValueError`, backend trả `415`.
- **Lời kể:** backend đặt `planned_by = "rules"` khi `AgentResult.events` có sự kiện `AgentEventKind.ERROR` hoặc `state.narrative` là `None`. Backend dùng `result.state.plan` và bỏ qua `new_questions`.
- **Việc "Kiểm tra số dư":** backend không truyền `reader_doubts` của giao dịch thật. Vụ có ghi chú bill giả thì backend thêm một dòng đánh dấu (`role = unrelated` đã xác nhận, `reader_doubts = [claimed_receipt]`) để `build_plan` thêm `check_real_balance`.
- **Hồ sơ:** backend tách kết quả của `report_text` và `dispute_text` thành các mục PDF theo các dòng tiêu đề "1. Thông tin chung" tới "6. Đề nghị", "1. Loại đề nghị", "2. Thông tin giao dịch", "3. Nội dung đề nghị". Dòng đầu (quốc hiệu) làm tiêu đề PDF.
- **Mức gấp:** `PlanItem.priority` 1, 2, 3 thành 90, 60, 30 trừ thứ tự trong nhóm (không dưới 80, 50, 0). `PlanItem.id` thành `rule_code`.

### 2.4 Khác với `agent/docs/integration-backend.md`

| Hướng dẫn của A | Backend làm | Lý do |
|---|---|---|
| Bước 1b: chỉ gửi ảnh đang chờ | Gửi kèm ảnh đã xử lý làm bối cảnh; chỉ tạo giao dịch có nguồn là ảnh mới | Giữ bối cảnh khi người dùng tải ảnh nhiều lần |
| Bước 2: gộp hai dòng lệch tối đa 2 phút | Thêm điều kiện hai dòng thuộc hai chứng cứ khác nhau | Hai lần chuyển cùng số tiền trên một sao kê không bị gộp |
| Bước 3: kiểm tra tin bằng thư viện | Làm đúng, thêm `checked_by` và log cảnh báo | |
| Bước 4b: viết lại `casework/domain/action_plan.py` | Gọi thư viện ở `infrastructure/agent_plan.py` | Domain của B chỉ được import thư viện chuẩn |
| Bước 6.4: xác nhận vụ gọi AI nếu đã có lời kể | Không gọi; chỉ `PUT /narrative` gọi AI, ngoài transaction | Không giữ khóa DB trong 10-30 giây |
| Bước 6: trả `events` | Trả `activity` và `planned_by` | Luật của B cấm khái niệm event |
| Bước 7: model viết mục diễn biến | Dùng lời kể người dùng đã gửi, không gọi model | Luật của B: chỉ dữ liệu người dùng đã xác nhận được vào PDF |
| Bước 7: thêm cột `transactions.counterparty_account` | Chưa thêm. Vụ có đúng một tài khoản nhận đã xác nhận thì ghi tài khoản đó cho mọi lần chuyển đi; nhiều tài khoản thì chỉ liệt kê | Kịp hạn |
| `VISION_TIMEOUT_SECONDS=90` | 120 | Một lần đọc tới 10 ảnh |

Chưa dùng: `new_questions` (câu hỏi do agent chọn), `prepare_documents` có model, `cluster.*`, `tools.case_urgency`, `CaseText` (văn bản dán vẫn lọc bằng code), `on_event`.

## 3. Deploy

1. **Database.** Repo không có bảng ghi migration đã chạy, nên kiểm bằng tay:

   ```sql
   SELECT
     to_regclass('public.idempotency_keys') IS NOT NULL AS has_002,
     EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'action_items' AND column_name = 'sources') AS has_003;
   ```

   Backup trước. `has_002 = false` thì chạy `alembic/upgrades/002_idempotency_and_versioning.sql` rồi `003_agent_integration.sql`; chỉ `has_003 = false` thì chạy `003`. Cả hai file chạy trong transaction và dùng `IF NOT EXISTS`. Không chạy `scripts/init_db.py` trên DB đang có dữ liệu.
2. **`backend/.env`** (danh sách đủ ở `backend/.env.example`): `OPENAI_API_KEY`, `GIOVANG_MODEL_ID_GPT_6_1_TERRA=gpt-6.1-terra`, `VISION_PROVIDER=giovang`, `GIOVANG_DAILY_BUDGET_USD`, `SCAM_CHECK_DAILY_BUDGET_USD`, `CORS_ALLOWED_ORIGINS` gồm địa chỉ frontend (ví dụ `["http://localhost:3000"]`), `STORAGE_PUBLIC_BASE_URL` là địa chỉ công khai của backend, cùng DB và secrets.
3. **Chạy** ở gốc repo: `docker compose up -d --build` (backend và worker; volume `giovang-data` giữ file chứng cứ và hai sổ chi tiêu). Frontend nằm trong profile riêng: `docker compose --profile frontend up -d --build`, sau khi C viết `frontend/Dockerfile`. Đã build và chạy thử backend; worker chưa chạy thử vì cần DB.
4. **Kiểm sau deploy:** `GET /health/live` trả 200; kiểm tra một tin, `checked_by` phải là `ai`; tải 6 ảnh ca chị Lan, xác nhận xong ra thiệt hại 6.440.000đ.
5. Backend đứng sau reverse proxy thì xem ghi chú trong `.env.example` ở gốc repo, để giới hạn tần suất tính theo IP người dùng.

## 4. Còn lại

- Gateway và chuyển dự phòng giữa nhiều nhà cung cấp model: A làm trong thư viện (xem 2.1).
- Kiểm tra tin nhắn chưa có trần tổng thời gian. Mỗi lần gọi model chờ tối đa `AI_CHECKER_TIMEOUT_SECONDS` trừ 5 giây (35 giây), nhưng thư viện có thể gọi lại khi đầu ra sai khuôn hoặc lỗi mạng.
- Khi request hết thời gian, luồng gọi model vẫn chạy tới khi lời gọi đang chờ hết hạn, và vẫn tính tiền.
- Chưa có endpoint nhập giao dịch bằng tay. AI lỗi thì `POST /processing` trả `503` và vụ không có giao dịch.
- Dòng bộ đọc gắn `unrelated` bị bỏ hẳn; người dùng không bật lại được.
