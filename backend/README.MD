# Giờ Vàng Backend

FastAPI modular monolith cho luồng hỗ trợ nạn nhân, kiểm tra lừa lần hai, bàn điều tra và API cảnh báo trước chuyển tiền.

## Chạy local

```powershell
uv sync
uv run uvicorn app.main:app --reload
```

## Chạy test

```powershell
uv run pytest
```

## Kiến trúc

```text
app/
├── main.py
├── worker.py
├── core/
│   ├── config.py
│   ├── db.py
│   ├── exceptions.py
│   ├── exception_handlers.py
│   ├── responses.py
│   ├── request_id.py
│   ├── security.py
│   ├── rate_limit.py
│   └── logging.py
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

`casework`, `investigation` và `risk_registry` dùng DDD-lite ở cấp feature với `web`, `application`, `domain` và `infrastructure`. `safety` giữ cấu trúc phẳng vì không cần persistence phức tạp.

Cross-feature chỉ gọi public facade trong `api.py`. Không import model, repository, service hoặc module nội bộ của feature khác.

Runtime xử lý đồng bộ trong cùng process. Backend không dùng broker, queue, outbox, pub/sub, SSE hoặc WebSocket.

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

Mọi exception được chuyển thành envelope bởi global handlers trong `app/core/exception_handlers.py`. Router không tự tạo error response.

## Tài liệu

- Quy tắc bắt buộc: `.kiro/steering/project-rules.md`
- Kế hoạch triển khai: `docs/implementation-plan.md`
- API contract: `docs/api/README.md`
- Database design: `docs/database-design.md`
