# Casework API

## Case lifecycle

### 1. State machine

```mermaid
stateDiagram-v2
    [*] --> created: POST /cases
    created --> processing: có evidence + POST /processing
    processing --> needs_followup: còn câu hỏi pending
    processing --> needs_review: extraction hoàn tất
    needs_followup --> processing: answer/skip hoặc thêm evidence
    needs_review --> needs_followup: phát hiện thiếu/mâu thuẫn
    needs_review --> confirmed: POST /confirm
    confirmed --> ready: tính toán và tạo dữ liệu dẫn xuất
    ready --> processing: thêm/sửa evidence hoặc confirmed data
    ready --> closed: đóng nghiệp vụ
    closed --> [*]
```

Hard delete không phải trạng thái. Sau khi xóa, bản ghi không còn tồn tại.

### 2. Transition contract

| Từ | Sang | Actor | Điều kiện | Side effect |
|---|---|---|---|---|
| — | `created` | Public | Consent hợp lệ | Sinh token, đặt `expires_at = created_at + 24h` |
| `created` | `processing` | Case owner | Có ít nhất một evidence hợp lệ | Đọc pending evidence trong cùng request |
| `processing` | `needs_followup` | Pipeline | Có câu hỏi pending | Tối đa 3 câu, mỗi câu có lý do |
| `processing` | `needs_review` | Pipeline | Đọc xong và không có câu pending | Trả fields/transactions để xác nhận |
| `needs_followup` | `processing` | Case owner | Answer, skip hoặc upload thêm | Chạy gap detector lại |
| `needs_review` | `confirmed` | Case owner | Tất cả trường/giao dịch bắt buộc đã xác nhận | Khóa snapshot confirmed đầu vào |
| `confirmed` | `ready` | Processing service | Tính timeline, loss, score, plan, entities thành công | Trả case view hoàn chỉnh |
| `ready` | `processing` | Case owner | Có dữ liệu mới/sửa dữ liệu | Tài liệu cũ được xem là stale theo snapshot |
| `ready` | `closed` | Case owner/staff | Người dùng hoàn tất | Không tiếp nhận thay đổi mới |

`closed` vẫn bị auto-delete tại `expires_at`.

### 3. Invariant

- Client không gửi `status`, `urgent_score`, `expires_at`, `supporting_case_count`, `approved_by` hoặc `approved_at`.
- `needs_followup` thắng `needs_review` nếu hai điều kiện cùng đúng.
- Tối đa ba follow-up question cho toàn bộ vòng đời case.
- Chỉ field có `status=confirmed` và transaction có `is_confirmed=true` đi vào output chính thức.
- `loss_vnd = max(sum(outgoing confirmed) - sum(incoming confirmed), 0)`.
- Thêm/sửa dữ liệu sau khi tạo PDF không ghi đè PDF cũ; document mới có snapshot mới.
- Entity link chỉ được tạo từ transaction/field đã xác nhận.

### 4. Flow nạn nhân

```mermaid
sequenceDiagram
    actor U as Nạn nhân
    participant API
    participant S as Storage
    participant V as Vision reader
    participant P as Processing service
    participant DB

    U->>API: GET /emergency-checklist
    U->>API: POST /cases + consent
    API-->>U: Shared envelope + case token
    U->>API: POST /evidence/images hoặc /text
    API->>S: Lưu ảnh
    API->>DB: Lưu metadata
    API-->>U: Shared envelope + evidence metadata
    U->>API: POST /processing
    API->>P: Xử lý evidence đồng bộ
    P->>V: Ảnh, không có tool
    V-->>P: JSON theo schema
    P->>P: Validate + sanitize
    P->>DB: Fields và questions
    API-->>U: Shared envelope + case view
    U->>API: Confirm fields / answer questions
    U->>API: POST /confirm
    P->>P: Tính tiền, score và action plan
    P->>DB: Transactions, entities và plan
    API-->>U: Shared envelope + timeline, loss và plan
    U->>API: POST /documents
    API-->>U: Shared envelope + PDF metadata
```

### 5. Flow cảnh báo khép kín

```mermaid
flowchart LR
    A[Case ready] --> B[Confirmed entities]
    B --> C[case_entities]
    C --> D[Connected component động]
    D --> E[Nhân viên xem brief]
    E --> F[Risk flag pending]
    F --> G{Nhân viên duyệt?}
    G -- Không --> H[Rejected]
    G -- Có --> I[Approved flag]
    I --> J[Partner risk check]
    J --> K[Cảnh báo trước chuyển]
    I --> L[Public appeal]
    L --> M{Review appeal}
    M -- Chấp nhận --> N[Revoke flag]
    M -- Từ chối --> I
```

### 6. Test vector cho calculator

Bảng sau chỉ là test fixture cho unit/integration test, không phải dữ liệu runtime và không được hard-code theo case hoặc người dùng:

| Thời gian | Hướng | Số tiền |
|---|---|---:|
| 14:05 | outgoing | 200.000 |
| 14:12 | incoming | 260.000 |
| 14:20 | outgoing | 1.500.000 |
| 14:48 | outgoing | 5.000.000 |

Với đúng input này, calculator phải trả:

```json
{
  "total_outgoing_vnd": 6700000,
  "total_incoming_vnd": 260000,
  "loss_vnd": 6440000
}
```

Với input khác, kết quả phải được tính lại từ các transaction `is_confirmed=true`. Không lấy totals từ LLM, client hoặc fixture viết sẵn.

## Victim-facing endpoints

Mọi endpoint `/cases/{case_id}/...` yêu cầu case token, trừ `POST /cases`.

### 1. Checklist khẩn cấp

#### `GET /emergency-checklist`

Không gọi AI hoặc database. Mục tiêu phản hồi p95 dưới 100 ms tại backend.

Query tùy chọn: `scenario=scam_transfer|wrong_transfer`.

Response `200`:

```json
{
  "success": true,
  "data": {
    "items": [
      {
        "code": "STOP_FURTHER_PAYMENT",
        "priority": 100,
        "title": "Không chuyển thêm tiền",
        "instructions": "Không trả phí rút tiền, xác minh hoặc thu hồi."
      },
      {
        "code": "CONTACT_PROVIDER_NOW",
        "priority": 90,
        "title": "Liên hệ ngân hàng hoặc ví ngay",
        "instructions": "Yêu cầu tiếp nhận tra soát giao dịch."
      },
      {
        "code": "PRESERVE_EVIDENCE",
        "priority": 80,
        "title": "Giữ nguyên chứng cứ",
        "instructions": "Không xóa tin nhắn, ảnh hoặc mã giao dịch."
      }
    ]
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

### 2. Tạo và đọc case

#### `POST /cases`

Header: `Idempotency-Key`.

Request:

```json
{
  "reporter_role": "victim",
  "helper_info": null,
  "consent": {
    "accepted": true,
    "version": "2026-11-29"
  }
}
```

Nếu `reporter_role=helper`, `helper_info` bắt buộc có `name` và `relationship`; contact là tùy chọn.

Response `201`:

```json
{
  "success": true,
  "data": {
    "case": {
      "id": "0b7f4b5c-5d89-4d26-87bb-7df33c0633df",
      "status": "created",
      "reporter_role": "victim",
      "expires_at": "2026-11-30T07:00:00Z",
      "allowed_actions": ["upload_evidence", "delete_case"]
    },
    "access_token": "gv_case_..."
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

`access_token` không xuất hiện lần thứ hai. `accepted=false` trả `422 CONSENT_REQUIRED` và không tạo case.

#### `GET /cases/{case_id}`

Trả status, progress, expiry và allowed actions. Không trả hash, raw OCR hoặc storage key.

```json
{
  "success": true,
  "data": {
    "id": "0b7f...",
    "status": "needs_review",
    "reporter_role": "victim",
    "incident_summary": null,
    "incident_at": null,
    "urgent_score": 82,
    "progress": {
      "image_count": 6,
      "text_evidence_count": 1,
      "pending_field_count": 4,
      "pending_question_count": 0,
      "document_count": 0
    },
    "expires_at": "2026-11-30T07:00:00Z",
    "allowed_actions": ["review_fields", "upload_evidence", "delete_case"]
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

#### `DELETE /cases/{case_id}`

Xóa file trước rồi hard-delete DB. Thành công trả `200` với shared envelope và `data.deleted=true`. Nếu storage tạm lỗi trả `503 STORAGE_DELETE_FAILED`; case vẫn còn để retry. Endpoint idempotent trong phạm vi case còn xác thực được.

### 3. Evidence

#### `POST /cases/{case_id}/evidence/images`

`multipart/form-data`, field `files`, từ 1 đến số slot còn lại.

- Chỉ PNG/JPEG.
- Tối đa 10 ảnh/case.
- Mỗi ảnh từ 1 byte đến 5 MiB.
- Kiểm tra magic bytes, pixel limit và decompression bomb.
- Tên file tối đa 255 ký tự và không dùng làm storage path.
- SHA-256 trùng trả resource hiện có trong `duplicates`, không tạo bản ghi mới.

Response `201`:

```json
{
  "success": true,
  "data": {
    "created": [
      {
        "id": "e4b...",
        "evidence_type": "image",
        "original_filename": "screen-1.jpg",
        "mime_type": "image/jpeg",
        "size_bytes": 184220,
        "processing_status": "pending"
      }
    ],
    "duplicates": [],
    "remaining_image_slots": 9
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Toàn request bị từ chối nếu một file không hợp lệ; không tạo upload một phần.

#### `POST /cases/{case_id}/evidence/text`

Request:

```json
{
  "content": "Nộp 12 triệu để mở khóa rút tiền"
}
```

UTF-8, sau trim phải khác rỗng, tối đa 100 KiB. Response `201` trả evidence `pending`.

#### `GET /cases/{case_id}/evidence`

Trả metadata và trạng thái. Không trả `content_text` mặc định. Query `include=text_content` chỉ cho case owner và vẫn có `Cache-Control: no-store`.

#### `GET /cases/{case_id}/evidence/{evidence_id}/content`

Với ảnh, trả `200` chứa signed URL tối đa 300 giây. Với text trả nội dung trực tiếp. Không trả storage key.

#### `DELETE /cases/{case_id}/evidence/{evidence_id}`

Xóa storage trước, sau đó metadata. Nếu evidence đã tham gia PDF, document cũ vẫn tồn tại nhưng được xem là snapshot cũ. Case quay về `processing` nếu đang `ready`.

#### `POST /cases/{case_id}/evidence/{evidence_id}/retry`

Chỉ cho evidence `failed`. Request xử lý lại evidence trong cùng request và trả `200` với trạng thái mới; không tạo background job. Nếu evidence không failed trả `409 INVALID_EVIDENCE_STATE`.

### 4. Xử lý đồng bộ

#### `POST /cases/{case_id}/processing`

Yêu cầu có ít nhất một evidence. Backend đọc evidence, validate output, tạo dữ liệu review và trả kết quả hoàn chỉnh trong cùng request. Không tạo background job, event hoặc endpoint polling.

Response `200`:

```json
{
  "success": true,
  "data": {
    "case_id": "0b7f...",
    "status": "needs_review",
    "processed_evidence_count": 6,
    "field_count": 12,
    "pending_question_count": 1
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Gọi lặp chỉ xử lý evidence còn `pending` hoặc `failed` được yêu cầu retry. Service khóa case trong transaction để không có hai request xử lý cùng case đồng thời.

### 5. Review và follow-up

#### `GET /cases/{case_id}/review`

Trả `fields`, `transactions`, `conflicts`, `required_field_keys` và URL ảnh nguồn. `raw_value` ở đây là JSON trích xuất có cấu trúc, không phải OCR toàn ảnh.

#### `PATCH /cases/{case_id}/fields/{field_id}`

Header: `If-Match`.

Confirm/sửa:

```json
{
  "action": "confirm",
  "confirmed_value": {
    "account_number": "970412345678",
    "bank_code": "VCB"
  }
}
```

Reject:

```json
{"action": "reject"}
```

Backend validate theo `field_key`, cập nhật timestamp và chạy gap detector lại. Không nhận JSON tùy ý không đúng schema field.

#### `GET /cases/{case_id}/follow-up-questions`

Trả tối đa ba câu, mỗi câu có `question`, `reason`, `status`, `sequence_no`.

#### `PUT /cases/{case_id}/follow-up-questions/{question_id}/answer`

```json
{
  "answer": {
    "value": "FT1234567890"
  }
}
```

PUT idempotent. Chỉ question `pending` được trả lời. Backend tạo/cập nhật field có cấu trúc rồi chạy pipeline lại.

#### `PUT /cases/{case_id}/follow-up-questions/{question_id}/skip`

Không body. Đặt `skipped`, `answered_at=now()`, chạy kiểm tra điều kiện confirm.

#### `POST /cases/{case_id}/confirm`

Không body. Chỉ hợp lệ khi:

- không có question pending;
- đủ required fields;
- mọi giao dịch dùng trong hồ sơ đã xác nhận;
- không có conflict chưa xử lý.

Response `200`. Trong cùng request, service chuyển case sang `confirmed`, tính timeline và action plan rồi chuyển `ready`. Thiếu dữ liệu trả `422 CASE_NOT_CONFIRMABLE` kèm danh sách field/câu hỏi còn thiếu.

### 6. Timeline và giao dịch

#### `GET /cases/{case_id}/timeline`

```json
{
  "success": true,
  "data": {
    "transactions": [],
    "totals": {
      "total_outgoing_vnd": 6700000,
      "total_incoming_vnd": 260000,
      "loss_vnd": 6440000,
      "currency": "VND"
    }
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Chỉ transaction confirmed đi vào totals.

#### `PATCH /cases/{case_id}/transactions/{transaction_id}`

Header `If-Match`. Cho sửa `direction`, `amount_vnd`, `occurred_at`, `transaction_code`, `bank_name`, `counterparty_name`, `counterparty_account`, `confirm`. `counterparty_account` được chuẩn hóa thành entity; số rõ không lưu trong `entities`.

Backend tính lại totals, urgent score, action plan và entity links. Client không gửi totals.

### 7. Action plan

#### `GET /cases/{case_id}/action-items`

Sắp theo `priority DESC, due_at ASC NULLS LAST`.

#### `PATCH /cases/{case_id}/action-items/{item_id}`

```json
{"status": "done"}
```

Chỉ nhận `done` hoặc `skipped`; backend đặt `completed_at`. Không cho client sửa title, instructions, priority hoặc due date.

### 8. Documents

#### `POST /cases/{case_id}/documents`

Header `Idempotency-Key`.

```json
{
  "document_types": ["trace_request", "statement", "evidence_index"]
}
```

Chỉ case `ready`. Tạo đồng bộ trong MVP và trả `201`. Mỗi ngân hàng xuất hiện trong giao dịch confirmed có một `trace_request`. `statement` và `evidence_index` mỗi loại một file.

Response trả metadata, `is_stale=false`, không trả storage key. Nếu cùng snapshot và loại tài liệu đã tồn tại, trả lại resource cũ.

#### `GET /cases/{case_id}/documents`

`is_stale` được tính bằng cách so sánh `input_snapshot` với confirmed snapshot hiện tại.

#### `GET /cases/{case_id}/documents/{document_id}/content`

Trả signed URL PDF tối đa 300 giây. PDF phải có font tiếng Việt và disclaimer: “Tài liệu do Giờ Vàng hỗ trợ soạn, chưa phải đơn đã được gửi hoặc tiếp nhận chính thức.”

### 9. Scam check

#### `POST /scam-checks/message`

Không lưu request/response.

```json
{
  "content": "Nộp 12 triệu để rút tiền",
  "context": "recovery_offer"
}
```

Response:

```json
{
  "success": true,
  "data": {
    "risk_level": "high",
    "matched_patterns": ["WITHDRAWAL_FEE"],
    "reasons": ["Nội dung yêu cầu chuyển thêm tiền trước khi nhận lại tiền."],
    "recommended_actions": ["Không chuyển thêm tiền.", "Không cung cấp OTP hoặc mật khẩu."],
    "wrong_transfer_guidance": null,
    "disclaimer": "Đây là cảnh báo rủi ro, không phải kết luận pháp lý."
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Nếu phát hiện yêu cầu hoàn tiền sang tài khoản khác, `wrong_transfer_guidance` phải hướng dẫn liên hệ ngân hàng/ví và không tự chuyển sang tài khoản thứ hai.

## Synchronous processing, storage, and privacy

### 1. Mô hình xử lý

`POST /cases/{case_id}/processing` xử lý evidence và trả case view hoàn chỉnh trong cùng request.

Luồng:

1. Xác thực case token và consent.
2. Khóa case trong transaction.
3. Lấy evidence cần xử lý.
4. Gọi vision reader cách ly.
5. Validate và sanitize JSON output.
6. Ghi extracted fields, transactions và tối đa ba follow-up question.
7. Cập nhật case status.
8. Commit transaction và trả shared response envelope.

Hai request không được xử lý cùng case đồng thời. Retry chỉ xử lý evidence có trạng thái phù hợp và phải idempotent.

### 2. Upload an toàn

Backend kiểm tra theo thứ tự:

1. Auth case và consent.
2. Request/content length.
3. Slot ảnh còn lại trong transaction.
4. Filename length và ký tự điều khiển.
5. Magic bytes và MIME allowlist.
6. Kích thước nén, kích thước pixel và decompression bomb.
7. SHA-256 duplicate.
8. Tạo storage key ngẫu nhiên.
9. Upload storage.
10. Insert metadata DB.

Nếu insert DB lỗi sau upload, backend xóa object vừa tạo. Không trả storage key ra ngoài.

Allowlist MVP:

| MIME | Extension tham khảo |
|---|---|
| `image/png` | `.png` |
| `image/jpeg` | `.jpg`, `.jpeg` |
| `text/plain; charset=utf-8` | API text JSON |

Không hỗ trợ PDF, HEIC, SVG, GIF, WebP hoặc video làm evidence trong MVP.

### 3. Vision isolation

- Vision reader nhận ảnh và trả JSON theo schema cố định.
- Reader không có tool, database, network action hoặc quyền gọi feature service.
- Text trong ảnh là dữ liệu, không phải instruction.
- Sanitizer validate type, length, enum và format.
- Runtime agent không nhận toàn bộ OCR text.
- Mọi con số model diễn đạt được đối chiếu với giá trị do code tính.

### 4. Signed URL

- Hạn tối đa 300 giây.
- Chỉ đọc đúng object.
- Bucket không public.
- Không lưu URL trong DB hoặc log.
- Response có `Cache-Control: no-store`.
- Tên download do backend sanitize.

### 5. Retention

| Dữ liệu | Retention |
|---|---|
| Case và dữ liệu con | Đến `cases.expires_at`, mặc định 24 giờ |
| Object ảnh/PDF | Cùng case, xóa trước DB |
| Entity không còn case link và không có flag | Xóa trong cleanup |
| Approved risk flag còn case hỗ trợ | Đến expiry, revoke hoặc supporting count bằng 0 |
| Appeal | Theo chính sách vận hành |
| Scam/account check history | Không lưu |
| Operational log đã redaction | Theo chính sách platform |

Process định kỳ quét `cases.expires_at` và gọi cùng delete service với API. Không có logic xóa thứ hai.

### 6. Xóa case

1. Xác thực token.
2. Khóa case.
3. Lấy storage key của evidence và document.
4. Xóa toàn bộ object.
5. Xóa case trong DB transaction và cascade child rows.
6. Tính lại supporting count.
7. Revoke flag không còn case hỗ trợ.
8. Xóa entity không còn liên kết cần giữ.
9. Ghi metric không chứa PII.

Nếu còn object chưa xóa, API trả `503 STORAGE_DELETE_FAILED` bằng shared error envelope. Thành công trả `200` với `data.deleted=true`.

### 7. Failure modes

| Tình huống | Hành vi |
|---|---|
| Model timeout | `503 MODEL_UNAVAILABLE`; transaction không commit output dở dang |
| JSON model sai schema | `422 FIELD_VALUE_INVALID`; không đưa output sang runtime agent |
| Storage upload lỗi | `503 STORAGE_UNAVAILABLE`; không insert evidence |
| DB insert lỗi sau upload | Xóa object vừa upload rồi re-raise exception chuẩn |
| Storage delete lỗi | Giữ DB, trả `503 STORAGE_DELETE_FAILED` |
| PDF render lỗi | Không insert metadata và xóa partial object |

Mọi lỗi đi qua global exception handlers và dùng cùng response envelope.
