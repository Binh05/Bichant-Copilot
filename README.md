# Giờ Vàng

Giờ Vàng là trợ lý AI dành cho người vừa bị lừa chuyển tiền. Sản phẩm giúp người dùng ngăn mất thêm tiền, dựng hồ sơ từ chứng cứ, lập kế hoạch xử lý và biến báo cáo đã được duyệt thành cảnh báo cho người tiếp theo.

Sản phẩm chạy độc lập, không kết nối ngân hàng thật, không tự chuyển tiền, không tự gửi đơn, không hứa thu hồi tiền và không kết luận một người phạm tội.

## Luồng sản phẩm

```text
Nạn nhân tạo vụ việc
→ tải ảnh hoặc dán nội dung
→ vision reader đọc chứng cứ cách ly
→ người dùng sửa và xác nhận dữ liệu
→ backend tính timeline và thiệt hại bằng code
→ tạo kế hoạch xử lý và hồ sơ PDF
→ nhân viên xem vụ liên quan và duyệt cảnh báo
→ API kiểm tra cảnh báo người tiếp theo trước khi chuyển tiền
```

## Kiến trúc

- Frontend: Next.js và TypeScript.
- Backend: FastAPI modular monolith.
- Database: PostgreSQL.
- File: local storage hoặc S3-compatible storage.
- AI: thư viện `agent/` (`giovang_agent`), backend gọi trong cùng tiến trình: bộ đọc ảnh cách ly, kiểm tra tin nhắn, một agent chọn việc theo lời kể. Tiền, hạn và trạng thái do code tính.
- Development: một commander agent điều phối các worker chuyên trách.

Runtime xử lý đồng bộ trong cùng process. Dự án không dùng Kafka, broker, queue, event bus, outbox, pub/sub, SSE hoặc WebSocket.

## Business feature

| Feature | Phạm vi |
|---|---|
| `casework` | Case, consent, evidence, extraction, review, follow-up, timeline, action plan, PDF, deletion và helper mode |
| `safety` | Checklist khẩn cấp, kiểm tra lừa lần hai và hướng dẫn chuyển nhầm |
| `investigation` | Hàng đợi ưu tiên, masking, liên kết vụ việc, graph component và cluster brief |
| `risk_registry` | Risk flag đã duyệt, partner account check và appeal |
| `interfaces/mcp` | Adapter MCP gọi lại public facade của feature, không chứa nghiệp vụ riêng |

`casework`, `investigation` và `risk_registry` dùng DDD-lite một lần ở cấp feature. `safety` giữ cấu trúc phẳng vì không cần persistence phức tạp.

## Cấu trúc repository

Cây dưới đây phân biệt phần đã có và cấu trúc đích của feature/frontend chưa triển khai.

```text
Bichant-Copilot/
├── .github/
│   └── workflows/
│       └── deploy.yml                  # Placeholder, chưa có workflow triển khai
├── backend/
│   ├── .kiro/
│   │   ├── agents/
│   │   │   ├── golden-hour-commander.md
│   │   │   ├── feature-worker.md
│   │   │   ├── integration-worker.md
│   │   │   ├── test-worker.md
│   │   │   ├── architecture-reviewer.md
│   │   │   └── security-reviewer.md
│   │   └── steering/
│   │       └── project-rules.md        # Luật bắt buộc cho mọi agent
│   │
│   ├── app/
│   │   ├── main.py                     # Composition root, middleware, health và router registration
│   │   ├── worker.py                   # Process định kỳ tự xóa case hết hạn
│   │   │
│   │   ├── core/                       # Hạ tầng dùng chung, không chứa nghiệp vụ
│   │   │   ├── config.py
│   │   │   ├── db.py
│   │   │   ├── responses.py            # Shared response envelope
│   │   │   ├── exceptions.py           # Error code, status và message tập trung
│   │   │   ├── exception_handlers.py   # Global exception pipeline
│   │   │   ├── request_id.py
│   │   │   ├── health.py
│   │   │   ├── security.py
│   │   │   ├── rate_limit.py
│   │   │   └── logging.py
│   │   │
│   │   ├── platform/                   # Adapter kỹ thuật thay thế được
│   │   │   ├── llm/
│   │   │   ├── storage/
│   │   │   ├── pdf/
│   │   │   └── scheduler/
│   │   │
│   │   ├── agent/                      # Runtime agent, policy guard và trace an toàn
│   │   │
│   │   ├── features/                   # Business feature, hiện đang chờ triển khai
│   │   │   ├── casework/               # Cấu trúc đích: DDD-lite
│   │   │   ├── safety/                 # Cấu trúc đích: flat feature
│   │   │   ├── investigation/          # Cấu trúc đích: DDD-lite
│   │   │   └── risk_registry/          # Cấu trúc đích: DDD-lite
│   │   │
│   │   └── interfaces/
│   │       └── mcp/                    # Adapter đích cho F-15
│   │
│   ├── docs/
│   │   ├── implementation-plan.md
│   │   ├── database-design.md
│   │   ├── table-specification.md
│   │   └── api/
│   │       ├── README.md
│   │       ├── conventions.md
│   │       ├── casework-api.md
│   │       ├── investigation-api.md
│   │       └── risk-registry-api.md
│   │
│   ├── tests/
│   │   ├── test_http_foundation.py
│   │   └── test_architecture_rules.py
│   ├── eval/
│   ├── seed/
│   ├── scripts/
│   ├── alembic/
│   ├── pyproject.toml
│   ├── uv.lock
│   └── Dockerfile                     # Placeholder
│
├── frontend/
│   ├── src/                           # Chưa khởi tạo source frontend
│   └── Dockerfile                     # Placeholder
├── docker-compose.yml                 # Placeholder
├── .env.example                       # Placeholder cấp monorepo
└── .cursorrules
```

## Cấu trúc feature đích

### Feature phức tạp

Áp dụng cho `casework`, `investigation` và `risk_registry`:

```text
app/features/<feature_name>/
├── api.py                             # Public facade duy nhất cho feature khác
├── contracts.py                       # DTO cross-feature
├── web/
│   ├── router.py
│   └── schemas/
├── application/                       # Một use case mỗi file, sở hữu transaction
├── domain/                            # Luật Python thuần
├── infrastructure/
│   ├── models/
│   └── repositories/
└── tests/
```

Không tạo một `service.py`, `repo.py`, `schemas.py` hoặc `models.py` chứa toàn bộ feature.

### Feature đơn giản

Áp dụng cho `safety`:

```text
app/features/safety/
├── router.py
├── schemas.py
├── service.py
├── rules.py
├── api.py
└── tests/
```

Không tạo layer hoặc file rỗng chỉ để đồng nhất hình thức.

## Luật phụ thuộc

Feature A chỉ được gọi feature B qua public facade:

```python
from app.features.feature_b.api import ...
```

Feature không được import `web`, `application`, `domain`, `infrastructure`, ORM model hoặc repository của feature khác. `core`, `platform` và runtime `agent` không import business feature.

Cross-feature API trả DTO, không trả ORM model, database row, repository hoặc HTTP response.

## Response và exception

Mọi JSON response dùng cùng envelope:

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

Mọi exception đi qua global handlers trong `backend/app/core/exception_handlers.py`. Router không tự `try/except`, không tự tạo `JSONResponse` và không trả error shape riêng.

## Chạy backend

Yêu cầu Python 3.12 và `uv`.

```powershell
cd backend
uv sync
uv run uvicorn app.main:app --reload
```

Health endpoints:

```text
GET /health/live
GET /health/ready
```

## Chạy test

```powershell
cd backend
uv run pytest -q
```

Test suite kiểm tra response/exception foundation, request ID, redaction, error header, import boundary, cấm event và cấm comment/docstring trong source Python.

## Tài liệu

- [Tổng hợp backend: mọi thứ backend đang làm (cho A và C)](backend/docs/backend-summary.md)
- [Kế hoạch triển khai](backend/docs/implementation-plan.md)
- [API contract](backend/docs/api/README.md)
- [API conventions](backend/docs/api/conventions.md)
- [Casework API](backend/docs/api/casework-api.md)
- [Investigation API](backend/docs/api/investigation-api.md)
- [Risk Registry API](backend/docs/api/risk-registry-api.md)
- [Database design](backend/docs/database-design.md)
- [Quy tắc bắt buộc cho agent](backend/.kiro/steering/project-rules.md)

## Trạng thái hiện tại

Backend đã có đủ bốn business feature (`safety`, `casework`, `investigation`, `risk_registry`), cổng MCP, worker và phần nối thư viện AI trong `agent/`. Danh sách đầy đủ những gì backend đang làm và những việc còn lại: [backend/docs/backend-summary.md](backend/docs/backend-summary.md). Frontend chưa có trong repo.
