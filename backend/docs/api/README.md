# Giờ Vàng API contract

**Base path:** `/api/v1`

Bộ tài liệu này là contract giữa frontend, backend, runtime agent, MCP adapter và ví mô phỏng.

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
| [conventions.md](conventions.md) | Envelope, exception, auth, status, error code, enum, masking và normalization |
| [casework-api.md](casework-api.md) | Case lifecycle, evidence, processing, review, timeline, action plan, documents và privacy |
| [investigation-api.md](investigation-api.md) | Staff queue, masked case, graph component, brief, risk review và appeal review |
| [risk-registry-api.md](risk-registry-api.md) | Partner risk check, public appeal, wallet demo và MCP adapter |

## Quy ước bắt buộc

- Mọi JSON response có `success`, `data`, `error`, `meta`.
- Mọi lỗi đi qua global exception handlers.
- Mọi response có `X-Request-ID` khớp `meta.request_id`.
- Runtime xử lý đồng bộ trong cùng process.
- Không dùng Kafka, broker, queue, event, outbox, SSE hoặc WebSocket.
- Download API trả metadata hoặc signed URL trong shared envelope.
- Delete thành công trả `200` với `data.deleted=true`.
- Public response không chứa PII, case ID nội bộ hoặc dữ liệu nạn nhân.

## Endpoint ownership

### `safety`

- `GET /emergency-checklist`
- `POST /scam-checks/message`

### `casework`

- `POST /cases`
- `GET /cases/{case_id}`
- `DELETE /cases/{case_id}`
- `/cases/{case_id}/evidence/*`
- `POST /cases/{case_id}/processing`
- `/cases/{case_id}/review`
- `/cases/{case_id}/follow-up-questions/*`
- `POST /cases/{case_id}/confirm`
- `/cases/{case_id}/timeline`
- `/cases/{case_id}/transactions/*`
- `/cases/{case_id}/action-items/*`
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