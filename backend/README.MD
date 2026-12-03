# Giờ Vàng Backend

Backend FastAPI modular monolith cho người vừa chuyển tiền cho kẻ lừa đảo: ngăn mất thêm tiền, dựng hồ sơ từ chứng cứ, hướng dẫn xử lý và đưa cảnh báo đã được staff duyệt tới người kiểm tra tiếp theo.

Hệ thống không kết nối ngân hàng thật, không tự chuyển tiền, không tự gửi đơn, không hứa thu hồi tiền và không kết luận một người phạm tội.

## Yêu cầu

- Python `>= 3.12`;
- [uv](https://docs.astral.sh/uv/);
- PostgreSQL;
- font TrueType có glyph tiếng Việt nếu tạo PDF.

## Cài dependency

```powershell
uv sync
```

Nếu chưa có `.env`, tạo từ mẫu:

```powershell
Copy-Item .env.example .env
```

Không commit `.env`. Tạo riêng từng server secret, ví dụ:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Điền tối thiểu:

```dotenv
DATABASE_HOST=<postgres-host>
DATABASE_PORT=6543
DATABASE_NAME=postgres
DATABASE_USER=<postgres-user>
DATABASE_PASSWORD=<postgres-password>
SIGNING_SECRET=<random-secret-at-least-32-characters>
ENTITY_FINGERPRINT_SECRET=<another-random-secret-at-least-32-characters>
CORS_ALLOWED_ORIGINS=["http://localhost:5173"]
```

Mỗi credential staff, partner và MCP phải có secret khác nhau, dài ít nhất 32 ký tự. Xem đầy đủ biến và format JSON trong [.env.example](.env.example).

## Khởi tạo PostgreSQL schema

Với database rỗng, cấu hình các biến `DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_NAME`, `DATABASE_USER`, `DATABASE_PASSWORD`, sau đó chạy:

```powershell
uv run python scripts/init_db.py
```

Script đọc [alembic/schema.sql](alembic/schema.sql), kết nối PostgreSQL với SSL bắt buộc và thực thi toàn bộ schema. Script này dùng các biến `DATABASE_*` riêng lẻ, không dùng `DATABASE_URL`.

Application runtime có thể dùng `DATABASE_URL` hoặc nhóm `DATABASE_*`. Không chạy schema init vào database có dữ liệu nếu chưa kiểm tra thay đổi và backup.

Database đã có dữ liệu: backup rồi chạy lần lượt các file trong [alembic/upgrades/](alembic/upgrades/) chưa áp dụng, ví dụ:

```powershell
psql "<postgres-url>" -f alembic/upgrades/003_agent_integration.sql
psql "<postgres-url>" -f alembic/upgrades/004_transaction_code_sources.sql
```

Bản nối thư viện agent cần `003_agent_integration.sql` (thêm `action_items.sources` và `evidence.reader_notes`, đều có giá trị mặc định). Thiếu hai cột này thì mọi request đọc evidence hoặc action item đều lỗi. `003_agent_integration.down.sql` xóa lại hai cột.

`004_transaction_code_sources.sql` thêm nguồn ảnh và mã đề xuất cho giao dịch đọc lại. Database mới đã có các cột này trong `schema.sql`.

## Chạy API

```powershell
uv run --env-file .env uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

`--env-file` đưa `OPENAI_API_KEY` và các biến `GIOVANG_*` vào biến môi trường của process; thư viện `giovang_agent` đọc từ đó, không qua `Settings`.

Các URL chính:

- business API: `http://localhost:8000/api/v1`;
- liveness: `http://localhost:8000/health/live`;
- readiness: `http://localhost:8000/health/ready`.

OpenAPI, Swagger UI và ReDoc bị tắt có chủ đích. Dùng [docs/api/README.md](docs/api/README.md) làm API contract.

CORS chỉ bật cho origin liệt kê trong `CORS_ALLOWED_ORIGINS`; wildcard bị từ chối. Backend dùng bearer/API key header, không dùng cookie credential.

## Chạy worker cleanup 24 giờ

Chạy process riêng:

```powershell
uv run python -m app.worker
```

Worker chạy tuần tự theo `WORKER_INTERVAL_SECONDS`, mặc định 300 giây, để:

- xóa case đã qua `expires_at` và file liên quan bằng cùng delete service với API;
- reconcile risk flag không còn case hỗ trợ;
- xóa idempotency record hết hạn.

Case có TTL mặc định 24 giờ; thời điểm xóa thực tế là lần quét đầu tiên sau khi hết hạn. Worker không dùng Celery, broker, queue hoặc event.

## Storage và PDF

Nếu không cấu hình, local storage dùng thư mục dưới OS temp. Có thể đặt:

```dotenv
STORAGE_LOCAL_ROOT=<private-storage-directory>
STORAGE_PUBLIC_BASE_URL=http://localhost:8000
PDF_FONT_PATH=<path-to-vietnamese-truetype-font>
```

Evidence/PDF API trả signed URL hết hạn ngắn trong JSON envelope. Không log hoặc lưu signed URL lâu dài.

## Vision reader

Mặc định vision bị tắt và xử lý ảnh trả `503 MODEL_UNAVAILABLE`. Bộ đọc dùng thư viện `giovang_agent` trong `../agent`, gọi trong cùng process:

```dotenv
VISION_PROVIDER=giovang
VISION_TIMEOUT_SECONDS=120
OPENAI_API_KEY=<openai-secret>
GIOVANG_MODEL_ID_GPT_6_1_TERRA=gpt-6.1-terra
GIOVANG_DAILY_BUDGET_USD=5
GIOVANG_MAX_CALLS_PER_CASE=40
GIOVANG_USAGE_LOG=<durable-path>/giovang/usage.jsonl
```

Các biến `OPENAI_API_KEY` và `GIOVANG_*` do thư viện đọc từ biến môi trường của process, không qua `Settings`. Khi bật vision, chạy API bằng:

```powershell
uv run --env-file .env uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Mọi ảnh của vụ (tối đa 10, gồm ảnh đã xử lý làm bối cảnh) được đọc trong một lần gọi model. Model chỉ trả dữ liệu theo khuôn `VisionCaseReading`; output luôn được validate và phải được người dùng xác nhận trước khi dùng cho timeline, PDF, graph hoặc cảnh báo. Thiếu khóa, hết ngân sách, lỗi mạng hoặc quá `VISION_TIMEOUT_SECONDS` đều trả `503 MODEL_UNAVAILABLE`.

Test của bộ đọc chạy offline bằng `FakeClient`:

```powershell
uv run pytest tests/test_platform_vision.py tests/test_platform_giovang_vision.py tests/test_integration_vision_provider.py
```

Chi tiết boundary, đổi dữ liệu, prompt injection và handoff F-10: [docs/ai-integration.md](docs/ai-integration.md).

## Auth local

Các credential là JSON list trong `.env`:

```dotenv
STAFF_CREDENTIALS=[{"key_id":"staff-local","secret":"<generated-staff-secret>","scopes":["console:read","risk:review","appeal:review"]}]
PARTNER_CREDENTIALS=[{"key_id":"partner-local","secret":"<generated-partner-secret>","scopes":["risk:check"]}]
```

- Victim dùng case token được `POST /api/v1/cases` trả đúng một lần.
- Staff gửi `Authorization: Bearer <staff_token>`.
- Partner gửi `X-API-Key: <partner_api_key>`.
- Không nhúng partner key vào bundle frontend production; dùng BFF/server-side.

## MCP adapter

Cấu hình credential MCP riêng:

```dotenv
MCP_CREDENTIALS=[{"key_id":"mcp-local","secret":"<generated-mcp-secret>","scopes":["mcp:check"]}]
MCP_CLIENT_KEY=<same-generated-mcp-secret>
MCP_TOOL_TIMEOUT_SECONDS=5
```

Chạy MCP stdio server:

```powershell
uv run python -m app.interfaces.mcp
```

Tools:

- `check_recipient_account`;
- `check_message_scam`.

MCP chỉ bọc public feature API nội bộ, không truy cập raw evidence, không tạo/duyệt risk flag và không thực hiện giao dịch.

## Test và lint

Chạy toàn bộ test:

```powershell
uv run pytest
```

Chạy lint:

```powershell
uv run ruff check .
```

Các nhóm test tích hợp quan trọng:

```powershell
uv run pytest tests/test_acceptance_http_contract.py tests/test_integration_app.py
uv run pytest tests/test_platform_vision.py tests/test_integration_vision_provider.py
uv run pytest app/features/casework/tests/test_casework_urgency.py app/features/investigation/tests/test_investigation_queue.py
```

## Kiến trúc

```text
app/
├── main.py
├── worker.py
├── core/
├── platform/
├── agent/
├── interfaces/
│   └── mcp/
└── features/
    ├── casework/
    ├── safety/
    ├── investigation/
    └── risk_registry/
```

`casework`, `investigation` và `risk_registry` dùng DDD-lite ở cấp feature. `safety` giữ cấu trúc phẳng. Cross-feature chỉ gọi public facade `feature.api`.

Runtime xử lý bằng lời gọi async trực tiếp trong cùng process. Sản phẩm runtime không phải multi-agent và không dùng Kafka, broker, queue, outbox, pub/sub, SSE hoặc WebSocket.

Mọi JSON response dùng một envelope và mọi exception đi qua global handlers:

```json
{
  "success": true,
  "data": {},
  "error": null,
  "meta": {
    "request_id": "req_..."
  }
}
```

## Tài liệu

- [Tổng hợp backend: mọi thứ backend đang làm (cho A và C)](docs/backend-summary.md)
- [Frontend integration](docs/frontend-integration.md)
- [AI integration và F-10 handoff](docs/ai-integration.md)
- [API contract](docs/api/README.md)
- [API conventions](docs/api/conventions.md)
- [Casework API](docs/api/casework-api.md)
- [Investigation API](docs/api/investigation-api.md)
- [Risk Registry API](docs/api/risk-registry-api.md)
- [Database design](docs/database-design.md)
- [Implementation plan](docs/implementation-plan.md)
