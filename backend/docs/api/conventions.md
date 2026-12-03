# Quy ước API và schema dùng chung

## HTTP, authentication, and security

### 1. HTTP và JSON

- Base path: `/api/v1`.
- JSON dùng `snake_case`.
- Thời gian dùng RFC 3339 UTC, ví dụ `2026-11-29T07:05:00Z`.
- Client có thể gửi offset; backend chuyển sang UTC khi lưu.
- Tiền là integer VND, không dùng float: `6440000`.
- UUID dùng chuỗi chuẩn.
- `Content-Type: application/json`, trừ request upload multipart. Download API trả metadata hoặc signed URL trong shared JSON envelope và không redirect trực tiếp.
- Mọi response có `X-Request-ID`; client có thể gửi `X-Request-ID`, backend chỉ chấp nhận định dạng an toàn.

### 2. Envelope duy nhất

Mọi JSON response, bao gồm thành công và lỗi, dùng `application/json` và cùng bốn trường gốc.

Thành công:

```json
{
  "success": true,
  "data": {
    "id": "0b7f4b5c-5d89-4d26-87bb-7df33c0633df"
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Collection đặt `items` và cursor bên trong `data`:

```json
{
  "success": true,
  "data": {
    "items": [],
    "next_cursor": null
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Lỗi:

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
    "request_id": "req_01J..."
  }
}
```

Không dùng RFC Problem Details, response dictionary tự do hoặc envelope riêng theo endpoint. Không dùng offset pagination cho console lớn. Cursor phải opaque và có chữ ký.

### 3. HTTP status

| Status | Dùng khi |
|---|---|
| `200` | Đọc, cập nhật hoặc xóa thành công; xóa trả `data.deleted=true` |
| `201` | Tạo resource đồng bộ |
| `400` | Request sai cú pháp hoặc tham số |
| `401` | Thiếu/sai staff hoặc partner credential |
| `403` | Credential hợp lệ nhưng thiếu scope |
| `404` | Không tồn tại hoặc case token không khớp |
| `405` | HTTP method không được endpoint hỗ trợ |
| `409` | Sai state, duplicate, stale version, idempotency conflict |
| `413` | File/request quá lớn |
| `415` | MIME không hỗ trợ |
| `422` | Request đúng cú pháp nhưng vi phạm luật nghiệp vụ |
| `429` | Quá rate limit; có `Retry-After` |
| `500` | Lỗi không dự kiến; chỉ trả mã lỗi chung và request ID |
| `503` | Dependency bắt buộc tạm thời không sẵn sàng |

### 4. Case token

Header:

```http
Authorization: Bearer gv_case_<random>
```

Yêu cầu:

- Ít nhất 256 bit entropy từ CSPRNG.
- Chỉ trả một lần khi `POST /cases` thành công.
- Database lưu hash có domain separation, ví dụ `SHA-256("case-token:v1:" || token)`.
- So sánh constant-time.
- Không truyền token trong URL, query, cookie không bảo vệ hoặc log.
- Mỗi request child resource phải kiểm tra đồng thời `case_id` và token.
- Case hết hạn, case không tồn tại và token sai cùng trả `404 CASE_NOT_FOUND`.

MVP không hỗ trợ khôi phục token. Mất token đồng nghĩa không thể mở lại case.

### 5. Staff token

Header:

```http
Authorization: Bearer <staff_token>
```

Token lấy từ secret environment trong MVP. Backend ánh xạ token thành principal có:

```json
{
  "subject": "staff-demo",
  "scopes": ["console:read", "risk:review", "appeal:review"]
}
```

| Scope | Quyền |
|---|---|
| `console:read` | Xem queue, case masked và component |
| `risk:review` | Tạo/duyệt/từ chối/thu hồi flag |
| `appeal:review` | Xem và xử lý appeal |

Không dùng cùng secret cho staff và partner.

### 6. Partner API key

Header:

```http
X-API-Key: <partner_api_key>
```

Chỉ có scope `risk:check`. API key không được truy cập case, evidence, console hoặc appeal nội bộ.

Key phải được hash khi cấu hình hỗ trợ nhiều key; log chỉ ghi `key_id`, không ghi key gốc.

### 7. Public endpoint

`GET /emergency-checklist`, `POST /scam-checks/message` và `POST /appeals` không yêu cầu credential nhưng phải có:

- rate limit theo IP đã băm;
- giới hạn body;
- chống spam đối với appeal;
- thông báo không lưu lịch sử check;
- không phản hồi khác biệt để lộ dữ liệu nội bộ ngoài kết quả được phép.

### 8. Idempotency

Các endpoint sau nhận header `Idempotency-Key`:

- `POST /cases`;
- `POST /cases/{id}/processing`;
- `POST /cases/{id}/documents`;
- `POST /console/risk-flags`;
- `POST /appeals`.

Quy tắc:

- 8–128 ký tự ASCII an toàn.
- Scope bởi principal + method + path.
- Cùng key và cùng request trả lại status/dữ liệu nghiệp vụ ban đầu, trừ `POST /cases`.
- `POST /cases` chỉ trả case token ở request thành công đầu tiên; replay cùng key, kể cả cùng body, trả `409 IDEMPOTENCY_KEY_REUSED` và không trả token hoặc response tạo case cũ.
- Cùng key nhưng body khác trả `409 IDEMPOTENCY_KEY_REUSED`.
- Frontend không tự động retry `POST /cases`; nếu mất response `201`, phải tạo case mới bằng key mới vì token không thể khôi phục.
- TTL tối thiểu 24 giờ.
- Để bền vững qua restart cần bảng idempotency; cache in-memory chỉ được xem là giới hạn demo.

### 9. Concurrency

Các resource có thể cập nhật dùng optimistic concurrency. Field, transaction và action item trả integer `version`; risk flag và appeal trả chuỗi `etag`. Client gửi:

```http
If-Match: "<version>"
```

Mutation thành công trả `ETag` mới. Thiếu `If-Match` trả `400 INVALID_REQUEST`; sai version trả `409 STALE_RESOURCE`.

### 10. Log và masking

Không log:

- case/partner/staff token;
- account number hoặc phone đầy đủ;
- raw evidence, raw OCR, pasted message;
- victim profile, appeal email/statement;
- signed URL, storage key, prompt, chain-of-thought;
- provider error có thể chứa request gốc.

Log được phép có `request_id`, endpoint template, status, latency, principal ID không nhạy cảm, error code và số lượng item.

### 11. CORS và browser security

- Chỉ allow origin frontend đã cấu hình.
- Không dùng `*` khi cho phép credential.
- Thêm `Cache-Control: no-store` cho case, console, appeal và signed URL response.
- Thêm `X-Content-Type-Options: nosniff`.
- CSP thuộc frontend nhưng phải chặn nhúng file/evidence từ origin không tin cậy.

## Shared schemas, errors, and codes

### 1. Error envelope

Lỗi dùng `application/json` và cùng envelope với response thành công:

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "CASE_NOT_CONFIRMABLE",
    "message": "Vụ việc chưa đủ điều kiện xác nhận.",
    "details": [
      {
        "field": "recipient.account_number",
        "code": "FIELD_REQUIRED",
        "message": "Cần xác nhận số tài khoản nhận."
      }
    ]
  },
  "meta": {
    "request_id": "req_01J..."
  }
}
```

`message` và `details` không chứa stack trace, SQL, provider response, secret hoặc PII. `app/core/exception_handlers.py` là nơi duy nhất chuyển exception thành HTTP response. Router không tự tạo error response.

### 2. Error code

| HTTP | Code | Trường hợp |
|---:|---|---|
| 400 | `INVALID_REQUEST` | JSON/query sai |
| 401 | `AUTHENTICATION_REQUIRED` | Thiếu staff/partner credential |
| 401 | `INVALID_CREDENTIAL` | Staff/partner credential sai |
| 403 | `INSUFFICIENT_SCOPE` | Thiếu scope |
| 404 | `CASE_NOT_FOUND` | Case không tồn tại, hết hạn hoặc token sai |
| 404 | `RESOURCE_NOT_FOUND` | Child resource không thuộc parent |
| 405 | `METHOD_NOT_ALLOWED` | HTTP method không được endpoint hỗ trợ |
| 409 | `INVALID_CASE_STATE` | Command không hợp lệ ở state hiện tại |
| 409 | `INVALID_EVIDENCE_STATE` | Retry/delete sai state |
| 409 | `EVIDENCE_DUPLICATE` | Dùng cho single upload nếu chọn không trả duplicate resource |
| 409 | `IMAGE_LIMIT_REACHED` | Vượt 10 ảnh |
| 409 | `STALE_RESOURCE` | `If-Match` sai |
| 409 | `STALE_COMPONENT` | Graph đổi từ lúc staff xem |
| 409 | `ACTIVE_RISK_FLAG_EXISTS` | Đã có flag active |
| 409 | `IDEMPOTENCY_KEY_REUSED` | Cùng key, body khác |
| 413 | `FILE_TOO_LARGE` | Trên 5 MiB |
| 413 | `REQUEST_TOO_LARGE` | Tổng multipart/body vượt limit |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | MIME ngoài allowlist |
| 422 | `VALIDATION_ERROR` | Request không qua validation schema |
| 422 | `CONSENT_REQUIRED` | Chưa đồng ý |
| 422 | `FIELD_VALUE_INVALID` | Confirmed value sai schema |
| 422 | `CASE_NOT_CONFIRMABLE` | Còn field/question/conflict |
| 422 | `DOCUMENT_INPUT_INCOMPLETE` | Chưa đủ dữ liệu PDF |
| 422 | `APPEAL_REFERENCE_INVALID` | Reference sai/hết hạn |
| 429 | `RATE_LIMITED` | Vượt quota |
| 500 | `INTERNAL_SERVER_ERROR` | Lỗi không dự kiến; response không lộ chi tiết nội bộ |
| 503 | `SERVICE_UNAVAILABLE` | Dependency bắt buộc tạm thời không sẵn sàng |
| 503 | `DATABASE_UNAVAILABLE` | Database tạm thời không sẵn sàng |
| 503 | `MODEL_UNAVAILABLE` | Model tạm lỗi |
| 503 | `STORAGE_UNAVAILABLE` | Storage tạm lỗi |
| 503 | `STORAGE_DELETE_FAILED` | Chưa xóa đủ file |

### 3. Enum chính

#### Case status

`created`, `processing`, `needs_review`, `needs_followup`, `confirmed`, `ready`, `closed`.

#### Evidence

- Type: `image`, `text`.
- Processing: `pending`, `processing`, `processed`, `failed`.

#### Extracted field

`extracted`, `confirmed`, `rejected`, `conflict`.

#### Transaction direction

`outgoing`, `incoming` từ góc nhìn nạn nhân.

#### Action item

`pending`, `done`, `skipped`.

#### Risk

- Level: `low`, `medium`, `high`, public thêm `unknown` khi không match.
- Flag status: `pending`, `approved`, `rejected`, `revoked`.
- Decision: `warn`, `no_match`.

#### Appeal

`open`, `resolved`, `rejected`.

### 4. Public risk reason codes

| Code | Ý nghĩa công khai | Điều kiện do code tính |
|---|---|---|
| `MULTIPLE_REPORTS` | Có từ hai báo cáo còn hiệu lực | Supporting distinct cases >= 2 |
| `SHARED_RECIPIENT_ACCOUNT` | Tài khoản nhận xuất hiện trong nhiều vụ | Entity role recipient ở >= 2 case confirmed/ready |
| `RECENT_REPORTS` | Có báo cáo gần đây | Incident nằm trong cửa sổ cấu hình |
| `REPEATED_TRANSFER_PATTERN` | Có mẫu nhiều lần chuyển tương tự | Rule deterministic trên transaction confirmed |
| `APPROVED_RISK_FLAG` | Đã được nhân viên duyệt | Flag status approved |

Không công khai reason code nội bộ chứa tên nạn nhân, case ID, số tiền cụ thể hoặc mô tả chưa xác minh.

### 5. Scam pattern codes

| Code | Mẫu |
|---|---|
| `WITHDRAWAL_FEE` | Nộp phí để rút tiền/mở khóa |
| `RECOVERY_SERVICE_FEE` | Dịch vụ thu hồi tiền yêu cầu trả trước |
| `WRONG_TRANSFER_REDIRECT` | Hoàn tiền sang tài khoản khác |
| `OTP_OR_PASSWORD_REQUEST` | Yêu cầu OTP, mật khẩu, mã xác thực |
| `IMPERSONATION` | Tự xưng cán bộ/luật sư/ngân hàng để thúc ép |
| `URGENCY_PRESSURE` | Thúc ép chuyển ngay, đe dọa mất quyền lợi |

Pattern match không phải kết luận pháp lý. Response luôn có disclaimer.

### 6. Field keys tối thiểu

| Field key | Confirmed schema |
|---|---|
| `victim.full_name` | string 1..200 |
| `victim.phone` | normalized string |
| `victim.address` | string 1..500 |
| `incident.summary` | string 1..5000 |
| `incident.started_at` | RFC 3339 datetime |
| `transaction.amount_vnd` | integer > 0 |
| `transaction.direction` | outgoing/incoming |
| `transaction.occurred_at` | RFC 3339 datetime |
| `transaction.code` | string <= 100 |
| `recipient.account_number` | structured `{account_number, bank_code}` |
| `recipient.name` | string <= 200 |
| `contact.phone` | normalized phone |
| `contact.url` | normalized URL |

Backend cần schema cụ thể theo field key. Không chấp nhận confirmed JSON tùy ý.

### 7. Masking

| Loại | Ví dụ |
|---|---|
| Bank account | `VCB •••• 1234` |
| Phone | `09••••5678` |
| Email | `o***@example.com` |
| Name | Chỉ trả initials hoặc không trả trong console mặc định |
| URL | Có thể trả hostname, bỏ path/query nhạy cảm |

### 8. Normalization

#### Bank account

- Unicode normalize NFKC.
- Trim và bỏ separator được phép như space/hyphen.
- Uppercase nếu hệ thống cho phép ký tự chữ.
- Kết hợp `bank_code + ":" + account_number` trước HMAC để tránh trùng giữa ngân hàng.

#### Phone

- Chuẩn hóa về E.164 khi đủ country context.
- Không suy đoán nếu không chắc; yêu cầu xác nhận.

#### URL

- Lowercase scheme/hostname.
- Bỏ default port và fragment.
- Không tự bỏ path/query nếu chúng là phần định danh cần nối; metadata public chỉ hiển thị hostname.

Quy tắc normalization phải version hóa. Thay đổi quy tắc mà không migrate fingerprint sẽ làm mất match.
