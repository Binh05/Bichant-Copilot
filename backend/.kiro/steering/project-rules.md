---
inclusion: always
---

# Luật bắt buộc của backend Giờ Vàng

File này là nguồn quy tắc cao nhất cho mọi agent trong workspace. Nếu README, tài liệu API, tài liệu database, code cũ hoặc task phụ mâu thuẫn với file này, agent phải tuân theo file này và báo mâu thuẫn cho commander.

## 1. Phạm vi sản phẩm

Giờ Vàng hỗ trợ người vừa chuyển tiền cho kẻ lừa đảo: ngăn mất thêm tiền, dựng hồ sơ từ chứng cứ, hướng dẫn xử lý và đưa báo cáo đã duyệt vào cảnh báo cho người tiếp theo.

Không kết nối ngân hàng thật, không tự chuyển tiền, không tự gửi đơn, không hứa thu hồi tiền và không kết luận một người phạm tội.

Multi-agent chỉ được dùng trong quá trình phát triển. Sản phẩm runtime không phải hệ multi-agent.

## 2. Kiến trúc tối giản

Backend là FastAPI modular monolith, dùng một PostgreSQL và một kho file.

Chỉ có bốn business feature:

- `casework`: F-02 đến F-07, F-09 và F-14.
- `safety`: F-01 và F-08.
- `investigation`: F-10 đến F-12.
- `risk_registry`: F-13 và US-16.

F-15 là adapter tại `app/interfaces/mcp`, không phải business feature mới.

Feature phức tạp `casework`, `investigation` và `risk_registry` dùng DDD-lite một lần ở cấp feature:

```text
app/features/<feature_name>/
├── __init__.py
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

`web` chỉ xử lý HTTP và shared response envelope. `application` chia theo use case, mỗi hành động nghiệp vụ một file và sở hữu transaction. `domain` chỉ chứa kiểu và luật Python thuần. `infrastructure` chứa SQLAlchemy model, repository cụ thể và adapter của feature. `api.py` là public facade duy nhất cho feature khác.

Không tạo `service.py`, `repo.py`, `schemas.py` hoặc `models.py` tổng hợp toàn bộ feature. Không tạo generic repository, base service hoặc unit-of-work framework. Tách file theo use case và nhóm dữ liệu có cùng lý do thay đổi.

Feature đơn giản `safety` giữ cấu trúc phẳng với `router.py`, `schemas.py`, `service.py`, `rules.py`, `api.py` và `tests/`. Không tạo layer hoặc file rỗng chỉ để đồng nhất hình thức.

Module con được đặt bên trong feature sở hữu nghiệp vụ. Không tách mỗi mã F thành một feature hoặc lặp lại bốn layer cho từng module con.

## 3. Tuyệt đối không dùng Kafka hoặc event

Cấm hoàn toàn:

- Kafka;
- message broker;
- event bus;
- domain event;
- event-driven communication;
- outbox;
- pub/sub;
- Redis Streams;
- RabbitMQ;
- Celery, Dramatiq hoặc hàng đợi task tương tự;
- SSE hoặc WebSocket cho progress;
- `app/core/events.py`;
- endpoint `/events` và bảng `agent_events` trong implementation mới.

Không tạo abstraction dự phòng cho queue hoặc broker.

Mọi luồng trong request dùng lời gọi hàm async trực tiếp. Cross-feature dùng `feature.api` đồng bộ trong cùng process. Xử lý vision của MVP chạy trong request xử lý. Frontend nhận kết quả hoàn chỉnh hoặc lỗi chuẩn, không poll event.

Tự xóa sau 24 giờ dùng một process định kỳ đơn giản quét `expires_at` và gọi trực tiếp cùng delete service với API. Không dùng queue.

## 4. Biên feature

Feature A chỉ được dùng feature B qua:

```python
from app.features.feature_b.api import ...
```

Cấm import `router`, `schemas`, `models`, `repo`, `service`, test hoặc module nội bộ của feature khác.

`api.py` chỉ nhận và trả DTO, protocol hoặc kiểu chuẩn Python. Không trả ORM model, SQLAlchemy row, repository hoặc service object.

Không gọi HTTP nội bộ giữa các feature. Không có phụ thuộc hai chiều. Nếu A gọi B và B cần gọi lại A, phải đổi ownership, đưa orchestration về caller hoặc gộp ranh giới; không dùng event để né vòng phụ thuộc.

`core`, `platform`, `agent` và `interfaces` không chứa nghiệp vụ. Composition root được phép import router và đăng ký dependency. `core`, `platform` và runtime `agent` không import feature.

Mỗi bảng và endpoint chỉ có một feature sở hữu. Shared file, migration và composition root chỉ được sửa tuần tự bởi integration worker.

## 5. Một response envelope duy nhất

Mọi JSON response, bao gồm thành công và lỗi, phải dùng đúng một hình dạng:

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

Response lỗi:

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "CASE_NOT_FOUND",
    "message": "Không tìm thấy vụ việc.",
    "details": []
  },
  "meta": {
    "request_id": "req_..."
  }
}
```

Quy tắc:

- Dùng `application/json` cho mọi JSON response.
- Không dùng RFC Problem Details hoặc `application/problem+json`.
- Không trả dictionary tự do ngoài envelope.
- Không đổi tên `success`, `data`, `error` hoặc `meta` theo endpoint.
- `data` có thể là object, list hoặc `null`; collection đặt `items` và pagination bên trong `data`.
- `error` là `null` khi thành công và luôn có `code`, `message`, `details` khi thất bại.
- `meta` luôn có `request_id`.
- Không dùng `204`; delete thành công trả `200` với envelope và `data.deleted = true`.
- File và PDF được trả bằng metadata hoặc signed URL trong envelope, không tạo response JSON ngoại lệ.
- HTTP status vẫn phản ánh đúng kết quả: 200, 201, 400, 401, 403, 404, 405, 409, 413, 415, 422, 429, 500 hoặc 503.

Chỉ định nghĩa envelope dùng chung một lần trong `app/core/responses.py` bằng Pydantic generic model và helper. `app/core/request_id.py` tạo hoặc xác thực request ID và gắn cùng giá trị vào response header cùng `meta.request_id`. Mọi router dùng implementation này.

## 6. Một exception pipeline duy nhất

Chỉ định nghĩa exception dùng chung trong `app/core/exceptions.py`.

Base exception bắt buộc chứa:

- `code` ổn định cho máy đọc;
- `message` an toàn cho người dùng;
- `status_code`;
- `details` có cấu trúc và không chứa PII.

Đăng ký global exception handler một lần tại composition root:

- `AppException` chuyển thành error envelope theo thuộc tính exception.
- `RequestValidationError` chuyển thành `VALIDATION_ERROR` với status 422.
- lỗi xác thực và phân quyền chuyển thành code chuẩn tương ứng.
- exception không dự kiến chuyển thành `INTERNAL_SERVER_ERROR` với status 500.

Exception 500 chỉ trả thông báo chung. Không trả stack trace, SQL, provider response, secret hoặc PII. Log nội bộ gắn `request_id` và dùng redaction.

Router không được viết `try/except` để tự tạo response lỗi. Router không được tự tạo `JSONResponse`, `Response` hoặc raise `HTTPException` với body riêng.

Service raise `AppException` hoặc subclass nghiệp vụ. Adapter bắt exception của database, model, storage hoặc nhà cung cấp tại boundary và chuyển sang `AppException` chuẩn. Không để exception của provider đi thẳng ra HTTP.

Không dùng `except Exception` rồi bỏ qua lỗi. Chỉ global handler được bắt lỗi không dự kiến; cleanup cục bộ phải re-raise sau khi cleanup.

Error code được định nghĩa tập trung, không viết string code tùy ý ở từng router.

## 7. An toàn và AI

- Checklist khẩn cấp không gọi AI hoặc DB.
- Vision reader chỉ nhận ảnh và trả JSON theo schema; không có tool, DB, network action, file write hoặc agent registry.
- Không đưa raw OCR hoặc toàn bộ chữ thô trong ảnh cho agent điều phối.
- Mọi output model là dữ liệu không đáng tin và phải validate.
- Model không tính tiền, quyết định quyền, approval hoặc state transition.
- Chỉ dữ liệu người dùng đã xác nhận được dùng cho timeline, PDF, graph và cảnh báo.
- Tiền là integer VND, không dùng float.
- Risk flag phải được nhân viên duyệt trước khi public API trả cảnh báo.
- UUID trong URL không phải credential; case token được hash và kiểm tra ownership của child resource.
- Upload kiểm tra magic bytes, tối đa 10 ảnh và 5 MiB mỗi ảnh.
- Không log token, secret, raw message, account đầy đủ, phone đầy đủ, ảnh, raw OCR, storage key hoặc signed URL.
- Xóa thủ công và tự xóa dùng cùng một service, xử lý cả DB và storage.
- Demo fixture không được quyết định output runtime.

## 8. Không comment và không overengineer

Không viết comment dòng, comment khối hoặc docstring giải thích code. Dùng tên rõ nghĩa, hàm ngắn, type và module để code tự diễn đạt.

Chỉ chấp nhận directive công cụ hẹp như `# noqa: <code>` hoặc `# type: ignore[<code>]` khi không có cách sửa sạch hơn. Không thêm TODO, NOTE, FIXME hoặc comment kể lại code.

Không tạo abstraction, fallback, compatibility layer, generic framework, base repository, service locator hoặc plugin system khi chưa có ít nhất hai use case thật sự.

Không thêm dependency khi thư viện chuẩn hoặc dependency hiện có giải quyết đủ yêu cầu. Dùng `uv` cho dependency và command Python.

## 9. Quy trình agent

Mỗi task phải ghi rõ feature, F/US, owned paths, no-touch paths, API dependency, acceptance criteria và test bắt buộc.

Không chạy song song hai task ghi cùng feature, migration, shared schema hoặc contract. Feature worker chỉ sửa feature được giao. Integration worker sửa tuần tự `main.py`, `core`, `platform`, runtime agent, migration và dependency.

Một task chỉ hoàn thành khi:

- response thành công và lỗi đều đúng envelope;
- exception đi qua global pipeline;
- không có Kafka, event hoặc queue;
- không có cross-feature import bị cấm;
- auth và ownership đúng;
- invariant nằm trong service transaction;
- không có comment/docstring giải thích;
- test có happy path, validation, lỗi nghiệp vụ và lỗi không dự kiến;
- log không chứa PII hoặc credential;
- command kiểm tra đã chạy và có kết quả cụ thể.
