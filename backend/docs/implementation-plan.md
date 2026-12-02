# Kế hoạch triển khai backend Giờ Vàng

## 1. Quyết định kiến trúc

Backend là FastAPI modular monolith với một PostgreSQL và một kho file.

Chỉ có bốn business feature:

| Feature | Phạm vi |
|---|---|
| `casework` | F-02 đến F-07, F-09, F-14 |
| `safety` | F-01, F-08 |
| `investigation` | F-10 đến F-12 |
| `risk_registry` | F-13, US-16 |

F-15 nằm tại `app/interfaces/mcp` và chỉ gọi `risk_registry.api`.

Không dùng Kafka, broker, event bus, domain event, outbox, pub/sub, task queue, SSE hoặc WebSocket. Không tạo `app/core/events.py`, endpoint `/events` hoặc implementation mới cho bảng `agent_events`.

Mọi xử lý nghiệp vụ là lời gọi async trực tiếp trong cùng process. Cross-feature chỉ gọi public facade trong `feature.api`. Vision processing của MVP chạy đồng bộ trong request. Tự xóa 24 giờ dùng một process định kỳ quét DB và gọi trực tiếp delete service.

## 2. Cấu trúc code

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
│   └── logging.py
├── platform/
│   ├── llm/
│   ├── storage/
│   ├── pdf/
│   └── scheduler/
├── agent/
├── interfaces/
│   └── mcp/
└── features/
    ├── casework/
    ├── safety/
    ├── investigation/
    └── risk_registry/
```

`casework`, `investigation` và `risk_registry` dùng DDD-lite một lần ở cấp feature:

```text
<feature>/
├── api.py
├── contracts.py
├── web/
│   ├── router.py
│   └── schemas/
├── application/
├── domain/
├── infrastructure/
│   ├── models/
│   └── repositories/
└── tests/
```

`application` chia theo use case và sở hữu transaction. `domain` chỉ chứa logic Python thuần. `infrastructure` chứa persistence và adapter cụ thể. Không tạo service, repository, schema hoặc model tổng hợp toàn feature.

`casework` chứa các use case extraction, follow-up, timeline, action plan, documents và privacy trong cùng aggregate.

`safety` giữ cấu trúc phẳng với `router.py`, `schemas.py`, `service.py`, `rules.py`, `api.py` và `tests/` vì không cần persistence phức tạp.

`investigation` chứa urgent scoring, masking, graph/component và cluster brief. `risk_registry` chứa approved flag, public account check, normalization và appeal.

## 3. Biên phụ thuộc

Phụ thuộc hợp lệ:

```text
main -> feature.web.router
feature.web -> feature.application, feature.web.schemas
feature.application -> feature.domain, feature.infrastructure
feature.application -> other_feature.api
feature.api -> feature.application, feature.contracts
feature.domain -> thư viện chuẩn
feature.infrastructure -> platform, core
platform -> core
agent -> platform, core
```

Phụ thuộc bị cấm:

```text
feature A -> feature B.web
feature A -> feature B.application
feature A -> feature B.domain
feature A -> feature B.infrastructure
feature A -> feature B test
core/platform/agent -> features
```

Không có dependency cycle. Không dùng event để né cycle. Nếu hai feature cần gọi nhau, commander phải đổi ownership hoặc orchestration trước khi code.

## 4. Response và exception foundation

Đây là task đầu tiên trước mọi endpoint.

Tạo:

- `app/core/responses.py`: `ApiResponse`, `ApiError`, `ResponseMeta`, response helper.
- `app/core/exceptions.py`: `AppException` và error code tập trung.
- `app/core/exception_handlers.py`: global handler cho app exception, validation và lỗi không dự kiến.
- request ID middleware dùng cùng `request_id` trong header, response meta và log.

Mọi JSON response có một shape:

```json
{
  "success": true,
  "data": {},
  "error": null,
  "meta": {"request_id": "req_..."}
}
```

Mọi error response có cùng shape, với `success=false`, `data=null` và `error` chứa `code`, `message`, `details`.

Không dùng RFC Problem Details, response dictionary tự do, local `JSONResponse`, local `HTTPException` body hoặc status 204.

Foundation hoàn thành khi có test cho:

- success response;
- app exception;
- request validation;
- auth error;
- unhandled exception được redaction;
- request ID khớp header, body và log context;
- delete success trả status 200 và envelope.

## 5. Trình tự triển khai

### Giai đoạn 0: nền tảng

1. Response envelope và global exception pipeline.
2. Request ID, logging redaction và CORS.
3. DB session và transaction convention.
4. Storage adapter.
5. Architecture test cho import boundary, event ban và comment ban.
6. Migration nền tảng.

Cổng hoàn thành:

- app khởi động;
- health endpoint dùng envelope;
- mọi lỗi test đều cùng shape;
- source không chứa Kafka, event bus, outbox hoặc queue implementation;
- migration chạy trên DB sạch.

### Giai đoạn 1: `safety`

Thực hiện F-01 và F-08 trước vì độc lập DB và tạo giá trị demo sớm.

Cổng hoàn thành:

- checklist trả dưới một giây, không gọi AI/DB;
- scam check bắt withdrawal fee, recovery service fee và wrong-transfer redirect;
- input bình thường không nhận cảnh báo hard-code;
- thành công và lỗi đều đúng envelope.

### Giai đoạn 2: `casework`

Thứ tự module nội bộ:

1. consent và create/get/delete case;
2. evidence upload;
3. isolated extraction;
4. review và follow-up;
5. timeline calculator;
6. action plan;
7. PDF documents;
8. auto-delete worker gọi trực tiếp delete service.

Cổng hoàn thành:

- không consent thì không upload;
- chỉ nhận PNG/JPEG thật, tối đa 10 ảnh và 5 MiB mỗi ảnh;
- case token A không truy cập resource case B;
- vision reader không có tool và agent không thấy raw OCR;
- chỉ dữ liệu confirmed đi vào timeline và PDF;
- ca Lan cho kết quả `6_440_000` bằng code;
- xóa case loại bỏ DB row và storage object;
- processing trả kết quả hoặc lỗi trong cùng request, không tạo event/polling.

### Giai đoạn 3: `investigation`

`investigation` gọi `casework.api` để lấy confirmed DTO và tự sở hữu query/model của console.

Cổng hoàn thành:

- queue sắp theo urgent score đã chốt;
- PII được mask;
- hai case chung định danh nối đúng;
- hai định danh khác nhau không nối;
- mọi số trong brief đến từ code;
- chưa có staff approval thì không công khai cảnh báo.

### Giai đoạn 4: `risk_registry`

`investigation` gọi trực tiếp `risk_registry.api` khi nhân viên approve. Không phát event.

Cổng hoàn thành:

- trước approve trả `NO_MATCH`;
- sau approve chỉ đúng định danh trả `WARN`;
- p95 dưới 500 ms;
- public response không chứa dữ liệu nạn nhân;
- appeal có workflow và error code chuẩn.

### Giai đoạn 5: MCP và hardening

- MCP chỉ bọc `risk_registry.api`, không viết lại nghiệp vụ.
- Chạy eval 30 ca, prompt injection và 200 vụ giả lập.
- Rate limit public endpoint và quota model.
- Deploy và chạy kịch bản với dữ liệu mới hoàn toàn.

## 6. Chia việc cho agent

Commander lập task graph trước khi giao việc. Một task phải có feature, F/US, owned paths, no-touch paths, API dependency, acceptance criteria và test bắt buộc.

Không chạy hai worker ghi cùng feature. `main.py`, `core`, `platform`, runtime agent, migration và dependency do integration worker sửa tuần tự.

Luồng task:

1. feature worker triển khai trong một feature;
2. test worker viết test độc lập;
3. architecture reviewer kiểm tra feature boundary, event ban, response shape và comment ban;
4. security reviewer kiểm tra trust boundary;
5. integration worker nối router, shared core và migration;
6. commander chạy cổng kiểm tra.

## 7. Definition of Done

Một task chỉ hoàn thành khi:

- không có Kafka, event, queue hoặc abstraction dự phòng;
- response thành công và lỗi dùng cùng envelope;
- exception đi qua global handler;
- không có router tự tạo error response;
- không import ruột feature khác;
- auth, ownership và invariant đúng;
- không log PII hoặc credential;
- không có comment/docstring giải thích;
- test bao phủ happy path, validation, lỗi nghiệp vụ và lỗi không dự kiến;
- command kiểm tra đã chạy và có kết quả cụ thể.

## 8. Quyết định còn thiếu

- Chốt công thức urgent score trước F-10.
- Chọn vision model sau benchmark tám ảnh.
- Chọn local hoặc S3-compatible storage trước F-02.
- Chọn WeasyPrint hoặc Playwright sau thử font tiếng Việt trên môi trường deploy.
