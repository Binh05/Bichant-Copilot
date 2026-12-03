# Deploy backend Giờ Vàng (kèm AI agent)

Cập nhật 03/12/2026, theo nhánh `feat/giovang-agent-be-integration` (PR #9). Backend và thư viện AI `agent/` chạy
chung một image Docker. Không có service AI riêng.

## 1. Thứ cần có

| Thứ | Ghi chú |
|---|---|
| Repo đã merge PR #9 | Cần cả thư mục `agent/` và `backend/`, build từ gốc repo |
| Project Supabase | Chỉ dùng làm PostgreSQL. Không cần Supabase Storage hay Auth |
| Khóa OpenAI | Có quyền gọi `gpt-6.1-terra`. Bản trên máy A ở `Bichant-Copilot/agent/.env` |
| Nơi chạy Docker | Railway, Render, Fly.io hoặc VPS. Yêu cầu ở mục 2 |
| Tên miền HTTPS cho backend | Nơi chạy thường cấp sẵn |

## 2. Yêu cầu với nơi chạy

| Yêu cầu | Lý do |
|---|---|
| Chạy được Docker, build từ gốc repo với `backend/Dockerfile` | Image cần cả `agent/` và `backend/` |
| Hai tiến trình từ cùng image | `backend` (API, cổng 8000) và `worker` (`python -m app.worker`, xóa vụ quá 24 giờ) |
| Volume bền gắn vào `/data`, dùng chung cho hai tiến trình | Ảnh, PDF (`/data/storage`) và sổ chi tiêu AI (`/data/giovang/usage.jsonl`) |
| Chỉ 1 bản API | Trần tiền AI và giới hạn tần suất đếm theo từng tiến trình |
| Timeout request ở proxy từ 180 giây | Đọc 6-10 ảnh mất 15-120 giây |
| RAM từ 1 GB | Xử lý ảnh bằng Pillow, gọi AI song song tối đa 8 lời gọi |
| Chạy liên tục tới hết 11/12/2026 | Không dùng gói tự ngủ khi không có truy cập |

## 3. Biến môi trường

Chép `backend/.env.example` thành `backend/.env` (chạy bằng compose), hoặc nhập từng biến vào mục Environment của nơi
chạy. Không commit file `.env`. `.gitignore` và `.dockerignore` đã chặn file này.

### Bắt buộc

| Biến | Giá trị | Lấy ở đâu |
|---|---|---|
| `DATABASE_HOST` | `aws-0-<vùng>.pooler.supabase.com` | Supabase, nút Connect, mục Transaction pooler |
| `DATABASE_PORT` | `6543` | Như trên. Backend đã tắt cache câu lệnh nên chạy được với pooler |
| `DATABASE_NAME` | `postgres` | |
| `DATABASE_USER` | `postgres.<mã-project>` | Như trên |
| `DATABASE_PASSWORD` | mật khẩu DB | Đặt khi tạo project. Quên thì Reset database password |
| `SIGNING_SECRET` | chuỗi ngẫu nhiên | Tự tạo (mục 3.1) |
| `ENTITY_FINGERPRINT_SECRET` | chuỗi ngẫu nhiên khác | Tự tạo. Đổi giá trị này thì mất liên kết giữa các vụ cũ |
| `STAFF_CREDENTIALS` | `[{"key_id":"staff-demo","secret":"<chuỗi ngẫu nhiên>","scopes":["console:read","risk:review","appeal:review"]}]` | Tự tạo. Token này để đăng nhập bàn điều tra |
| `OPENAI_API_KEY` | khóa OpenAI | Chép từ `agent/.env` |
| `GIOVANG_MODEL_ID_GPT_6_1_TERRA` | `gpt-6.1-terra` | |
| `CORS_ALLOWED_ORIGINS` | `["http://localhost:3000","https://<miền-frontend>"]` | Địa chỉ giao diện của C |
| `STORAGE_PUBLIC_BASE_URL` | `https://<miền-backend>` | Thiếu thì link mở ảnh nguồn và PDF bị hỏng |

### Nên đặt

| Biến | Giá trị đề xuất | Ghi chú |
|---|---|---|
| `GIOVANG_DAILY_BUDGET_USD` | `5` | Trần tiền AI mỗi ngày cho đọc ảnh, câu hỏi, lời kể, tóm tắt cụm. Một vụ khoảng 0,01-0,06 USD |
| `SCAM_CHECK_DAILY_BUDGET_USD` | `2` | Trần riêng cho kiểm tra tin nhắn (endpoint công khai). Một tin khoảng 0,002 USD |
| `PARTNER_CREDENTIALS` | `[{"key_id":"partner-demo","secret":"<chuỗi ngẫu nhiên>","scopes":["risk:check"]}]` | Cho ví mô phỏng gọi `POST /risk-checks/accounts` |

Image đã đặt sẵn `VISION_PROVIDER=giovang`, `VISION_TIMEOUT_SECONDS=120`, `PDF_FONT_PATH`, `STORAGE_LOCAL_ROOT` và
`GIOVANG_USAGE_LOG`. Các biến khác (S3, MCP, giới hạn tần suất, timeout AI) để mặc định.

### 3.1 Tạo chuỗi ngẫu nhiên

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Mỗi biến một giá trị riêng. Các secret trong `STAFF_CREDENTIALS` và `PARTNER_CREDENTIALS` dài ít nhất 32 ký tự và không
được trùng nhau.

## 4. Database (chạy một lần)

Trước hết, xem DB đã có bảng chưa. Chạy câu dưới trong Supabase, SQL Editor:

```sql
SELECT
  to_regclass('public.cases') IS NOT NULL AS has_tables,
  to_regclass('public.idempotency_keys') IS NOT NULL AS has_002,
  EXISTS (SELECT 1 FROM information_schema.columns
          WHERE table_name = 'action_items' AND column_name = 'sources') AS has_003,
  EXISTS (SELECT 1 FROM information_schema.columns
          WHERE table_name = 'transactions' AND column_name = 'suggested_transaction_code') AS has_004,
  EXISTS (SELECT 1 FROM information_schema.columns
          WHERE table_name = 'followup_questions' AND column_name = 'target_field') AS has_005;
```

- **`has_tables = false` (DB trống):** từ thư mục `backend`, chạy `uv run python scripts/init_db.py`. Lệnh dùng
  `schema.sql`, đã gồm mọi cột tới bản 005. Có thể thay bằng cách dán `backend/alembic/schema.sql` vào SQL Editor.
  Không chạy lệnh này trên DB đã có bảng.
- **DB đã có bảng:** backup trước. Rồi chạy, theo thứ tự, mọi file còn `false`:
  `alembic/upgrades/002_idempotency_and_versioning.sql`, `003_agent_integration.sql`,
  `004_transaction_code_sources.sql`, `005_agent_follow_up_questions.sql`. Mỗi file chạy trong một transaction và chạy
  lại không lỗi. Mỗi file có bản `.down.sql` để hạ cấp.

## 5. Build và chạy

### Bằng docker compose (VPS hoặc máy có Docker)

```bash
git pull
docker compose up -d --build
docker compose ps
docker compose logs -f backend
```

Compose đọc `backend/.env`, chạy `backend` và `worker`, tạo volume `giovang-data` cho `/data`. Frontend nằm trong profile
riêng: `docker compose --profile frontend up -d --build`, khi C đã có `frontend/Dockerfile`.

### Trên Railway, Render, Fly.io

1. Tạo service từ repo. Build context là gốc repo, Dockerfile là `backend/Dockerfile`.
2. Nhập các biến ở mục 3 vào phần Environment.
3. Gắn volume bền vào `/data`.
4. Tạo service thứ hai từ cùng image, lệnh khởi động `python -m app.worker`, cùng biến môi trường và cùng volume. Nếu
   nơi chạy không cho hai service dùng chung volume thì worker vẫn xóa được dữ liệu trong DB; file của vụ hết hạn sẽ
   nằm lại trên volume của API, cần dọn tay.
5. Health check: `GET /health/live`. Cổng 8000.
6. Tăng timeout request lên 180 giây nếu nơi chạy cho chỉnh.

## 6. Kiểm sau khi deploy

```powershell
cd backend
uv run python scripts/smoke_deploy.py https://<miền-backend>
```

Script cần mạng tới backend và thư mục `agent/eval/images/lan` trong repo. Mất 2-4 phút, tốn khoảng 0,08 USD. Script
in ĐẠT hoặc KHÔNG ĐẠT cho từng mục rồi tự xóa vụ thử:

| Mục | Đúng khi |
|---|---|
| Backend sẵn sàng | `GET /health/ready` trả 200 (kết nối được DB) |
| Checklist | 4 việc, việc nào cũng có nguồn |
| 4 tin mẫu | `checked_by = "ai"`; tin chuyển nhầm có các bước hướng dẫn; tin đòi phí rút tiền và tin "lấy lại tiền" ở mức `high`; tin rủ đi ăn ở mức `low` |
| Ca chị Lan | 6 ảnh đọc được, đúng 4 giao dịch, có mã giao dịch khoản 5.000.000đ, tối đa 3 câu hỏi |
| Xác nhận | Thiệt hại 6.440.000đ |
| Việc cần làm | Ít nhất 4 việc, có nguồn |
| Lời kể | `planned_by = "ai"`, có thêm việc |
| PDF | 3 file tải được |

Khi mục nào KHÔNG ĐẠT:

| Hiện tượng | Thường do |
|---|---|
| Không qua bước "Backend sẵn sàng" | Sai `DATABASE_*`, hoặc chưa chạy mục 4 |
| `checked_by = rules`, `planned_by = rules`, đọc ảnh trả `503 MODEL_UNAVAILABLE` | Thiếu hoặc sai `OPENAI_API_KEY`, `GIOVANG_MODEL_ID_GPT_6_1_TERRA`, hoặc đã hết trần tiền trong ngày |
| Đọc ảnh bị ngắt giữa chừng | Timeout ở proxy dưới 180 giây |
| PDF không tải được | Sai `STORAGE_PUBLIC_BASE_URL`, hoặc thiếu volume `/data` |
| Giao diện báo lỗi CORS | Chưa có miền frontend trong `CORS_ALLOWED_ORIGINS` |

## 7. Theo dõi tới hết 11/12

- **Mỗi ngày:** xem log có lỗi `500` hay `503` không; xem `/data/giovang/usage.jsonl` (chỉ có số token, tiền, id, không
  có nội dung) để biết tiền AI đã dùng.
- **Hết trần tiền:** đọc ảnh trả `503`, người dùng vẫn nhập giao dịch tay được; kiểm tra tin nhắn rơi về luật
  (`checked_by = "rules"`). Muốn tăng thì sửa hai biến ngân sách rồi khởi động lại.
- **Đổi khóa OpenAI:** sửa `OPENAI_API_KEY` rồi khởi động lại cả `backend` và `worker`.
- **Model dự phòng:** đặt `DEEPINFRA_API_KEY`, `GIOVANG_MODEL_ID_DEEPSEEK_V4_1_FLASH`, rồi đổi ba biến
  `GIOVANG_READER_MODEL`, `GIOVANG_AGENT_MODEL`, `GIOVANG_CHECKER_MODEL` sang `deepseek-v4.1-flash`. Bản này đọc kém hơn
  Terra (172/182 trường so với 182/182).

## 8. Gửi cho C sau khi deploy

- Địa chỉ backend: `https://<miền-backend>/api/v1`.
- Tài liệu: `backend/docs/frontend-integration.md`, `agent/docs/integration-frontend.md`.
- Token nhân viên (secret trong `STAFF_CREDENTIALS`) để làm bàn điều tra. Gửi riêng, không dán vào repo hay nhóm chat
  công khai.
- Ảnh thử: `agent/eval/images/lan/img-1.png` tới `img-6.png`, `agent/eval/images/lan_followup/img-7.png`.
- 4 tin mẫu ở mục 6.
- Nhờ thêm miền frontend vào `CORS_ALLOWED_ORIGINS` khi C có địa chỉ thật.
