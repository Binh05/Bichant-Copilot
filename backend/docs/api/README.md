# Giờ Vàng API contract

**Base path:** `/api/v1`

Bộ tài liệu này là contract giữa frontend, backend, vision runtime, MCP adapter và ví mô phỏng. OpenAPI, Swagger UI và ReDoc bị tắt có chủ đích trong runtime; dùng các file dưới đây thay cho `/openapi.json`, `/docs` hoặc `/redoc`.

## Nguồn ưu tiên

1. `.kiro/steering/project-rules.md`.
2. `docs/api/conventions.md`.
3. Tài liệu API của feature sở hữu endpoint.
4. `alembic/schema.sql`.
5. `docs/database-design.md`.

Nếu implementation, README hoặc tài liệu khác mâu thuẫn với thứ tự trên, agent phải dừng và báo commander.

## Tài liệu

| File | Phạm vi |
|---|---|
| [Frontend integration](../frontend-integration.md) | Base URL, CORS, auth, endpoint theo màn hình, fetch helper và victim flow |
| [AI integration](../ai-integration.md) | Vision provider, structured output, prompt injection, test/eval và handoff F-10 |
| [conventions.md](conventions.md) | Envelope, exception, auth, status, error code, enum, masking và normalization |
| [casework-api.md](casework-api.md) | Case lifecycle, evidence, processing, review, timeline, action plan, documents và privacy |
| [investigation-api.md](investigation-api.md) | Staff queue, masked case, graph component, brief, risk review và appeal review |
| [risk-registry-api.md](risk-registry-api.md) | Partner risk check, public appeal, wallet demo và MCP adapter |

Handoff F-10 của worktree hiện tại nằm trong [AI integration](../ai-integration.md): baseline `hackathon-v1` ở `app/features/casework/domain/urgency.py`. Ghi chú cũ về `triage_queue/scoring.py` trong `investigation-api.md` không khớp implementation hiện tại và chưa được sửa vì file đó nằm ngoài phạm vi tài liệu được giao.

## Quy ước bắt buộc

- Mọi JSON response có `success`, `data`, `error`, `meta`.
- Mọi lỗi đi qua global exception handlers.
- Mọi response có `X-Request-ID` khớp `meta.request_id`.
- Runtime xử lý đồng bộ trong cùng process.
- Không dùng Kafka, broker, queue, event, outbox, SSE hoặc WebSocket.
- Download API trả metadata hoặc signed URL trong shared envelope.
- Delete thành công trả `200` với `data.deleted=true`.
- `POST /cases` chỉ trả ID case vừa tạo và case token một lần; public risk/scam/appeal response không chứa case ID nguồn, PII hoặc dữ liệu nạn nhân.

## Endpoint ownership

### `safety`

- `GET /emergency-checklist`
- `POST /scam-checks/message`
- `POST /scam-checks/image`

### `casework`

- `POST /cases`
- `GET /cases/{case_id}`
- `DELETE /cases/{case_id}`
- `/cases/{case_id}/evidence/*`
- `POST /cases/{case_id}/processing`
- `/cases/{case_id}/review`
- `/cases/{case_id}/follow-up-questions/*`
- `PUT /cases/{case_id}/reporter`
- `POST /cases/{case_id}/confirm`
- `/cases/{case_id}/timeline`
- `/cases/{case_id}/transactions/*`
- `POST /cases/{case_id}/transactions` để nhập giao dịch bằng tay
- `/cases/{case_id}/action-items/*`
- `PUT /cases/{case_id}/narrative`
- `/cases/{case_id}/documents/*`

### `investigation`

- `GET /console/cases`
- `GET /console/cases/{case_id}`
- `GET /console/cases/{case_id}/component`
- `POST /console/cases/{case_id}/component/brief`
- `/console/risk-flags/*`
- `/console/appeals/*`

### `risk_registry`

- `POST /risk-checks/accounts`
- `POST /appeals`

### Vận hành

- `GET /health/live`
- `GET /health/ready`

### Adapter

- MCP `check_recipient_account`
- MCP `check_message_scam`

`/wallet-demo` là route frontend và không tạo giao dịch thật.
