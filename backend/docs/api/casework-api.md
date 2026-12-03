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
    P->>V: Ảnh và văn bản dán, không có tool
    V-->>P: JSON theo schema
    P->>P: Validate + sanitize
    P->>DB: Fields và transactions
    P->>P: Agent chọn câu hỏi (chỉ thấy số, giờ, enum)
    P->>DB: Tối đa 3 câu hỏi mỗi vụ
    API-->>U: Shared envelope + case view
    U->>API: PUT /reporter, confirm fields / answer questions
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

Không gọi AI hoặc database. Mục tiêu phản hồi p95 dưới 100 ms tại backend. Câu chữ và nguồn lấy từ tập kiến thức của thư viện `giovang_agent` (Ngân hàng Nhà nước, công an, ngân hàng).

Query tùy chọn: `scenario=scam_transfer|wrong_transfer`.

- Không có `scenario` hoặc `scam_transfer`: 4 việc bắt buộc `stop_transfers`, `call_bank_hotline`, `keep_evidence`, `report_police`.
- `wrong_transfer`: 4 bước `WRONG_TRANSFER_1` đến `WRONG_TRANSFER_4` cho người nhận tiền "chuyển nhầm", nguồn Công an TP Hà Nội và Cục Cảnh sát hình sự.

Response `200`:

```json
{
  "success": true,
  "data": {
    "items": [
      {
        "code": "stop_transfers",
        "priority": 100,
        "title": "Không chuyển thêm bất kỳ khoản nào",
        "instructions": "Dù đã chuyển bao nhiêu, thấy dấu hiệu lừa đảo thì dừng lại ngay. ...",
        "sources": [
          {
            "org": "Công an TP.HCM (theo Tuổi Trẻ)",
            "label": "Công an TP.HCM",
            "title": "Khi nghi ngờ bị lừa đảo, trong 30 phút đầu người dân cần làm gì?",
            "url": "https://tuoitre.vn/...",
            "published": "09/10/2026"
          }
        ]
      }
    ]
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Mỗi việc có ít nhất một `sources`. `label` là tên ngắn để hiện, `org` là tên đầy đủ kèm báo đăng, `published` dạng `dd/mm/yyyy` hoặc rỗng.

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

Khi `POST /processing`, văn bản được đọc bằng AI cùng lần đọc ảnh (ví dụ tin nhắn SMS biến động số dư thành giao dịch), và vẫn được lọc số điện thoại, link bằng code. Mỗi lần đọc gửi tối đa 5 văn bản, mỗi văn bản tối đa 4.000 ký tự đầu. Văn bản mới được gửi trước, văn bản đã đọc gửi kèm làm bối cảnh nếu còn chỗ. Văn bản mới vượt quá 5 chỉ được lọc bằng code.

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

Mọi ảnh và văn bản `pending` được đọc trong một lần gọi model. Ảnh và văn bản đã `processed` của vụ được gửi kèm làm bối cảnh (tối đa 10 ảnh và 5 văn bản) để model nhận ra một giao dịch xuất hiện trên nhiều chứng cứ, khoản "lãi mồi" và biên lai giả; giao dịch chỉ nằm trên chứng cứ cũ không được tạo lại. Văn bản dán vẫn được lọc số điện thoại và link bằng code như trước.

Sau khi ghi kết quả đọc, backend cho agent của thư viện chọn câu hỏi bổ sung (mục 5). Lời gọi này nằm ngoài transaction và chờ tối đa 45 giây. Request thường mất 20-90 giây, phần đọc tối đa `VISION_TIMEOUT_SECONDS` (mặc định 120).

Response `200`:

```json
{
  "success": true,
  "data": {
    "case_id": "0b7f...",
    "status": "needs_review",
    "processed_evidence_count": 6,
    "field_count": 12,
    "pending_question_count": 1,
    "failed_evidence_count": 0
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

| Kết quả | Ý nghĩa |
|---|---|
| `200`, `failed_evidence_count > 0` | Model đọc được lô nhưng một số ảnh hỏng hoặc không đọc được. Các ảnh đó chuyển `failed` với `error_code = UNSUPPORTED_MEDIA_TYPE`; các ảnh khác vẫn được ghi. |
| `503 MODEL_UNAVAILABLE` | Thiếu khóa, hết ngân sách ngày hoặc 40 lần gọi mỗi vụ, lỗi mạng, model quá tải hoặc quá thời gian khi đọc ảnh. Không ghi gì, evidence vẫn `pending`, gọi lại với `Idempotency-Key` mới. Nếu lần đọc chỉ có văn bản thì không trả lỗi: văn bản được lọc bằng code và chuyển `processed`. |
| `422 FIELD_VALUE_INVALID` | Output model sai khuôn. Mọi ảnh của lô chuyển `failed`, dùng `/retry` cho từng ảnh. |

Gọi lặp chỉ xử lý evidence còn `pending` hoặc `failed` được yêu cầu retry. Lời gọi model nằm ngoài transaction; trước khi ghi, service khóa case và kiểm tra evidence không đổi trong lúc chờ model, đổi thì trả `409 INVALID_CASE_STATE` và không ghi gì.

### 5. Review và follow-up

#### `GET /cases/{case_id}/review`

Trả `fields`, `transactions`, `conflicts`, `required_field_keys`, URL ảnh nguồn (`source_images`) và ghi chú của bộ đọc (`notes`). `raw_value` ở đây là JSON trích xuất có cấu trúc, không phải OCR toàn ảnh.

`notes` là cảnh báo do code viết, hiện tại chỉ có `kind = "claimed_receipt"`: ảnh biên lai người kia gửi trong tin nhắn có thể là bill giả, nên không thành giao dịch và không tính vào thiệt hại. Ảnh có ghi chú luôn có trong `source_images`.

```json
"notes": [
  {
    "evidence_id": "5c1e...",
    "kind": "claimed_receipt",
    "message": "Ảnh biên lai 12.000.000 đ trong tin nhắn có thể là bill giả, chưa tính vào thiệt hại."
  }
]
```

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

#### Câu hỏi bổ sung được tạo thế nào

Sau mỗi lần `POST /processing` (và `POST /evidence/{id}/retry`):

1. Code liệt kê chỗ thiếu của các giao dịch trong vụ: thiếu mã giao dịch, ngân hàng của người chuyển, tài khoản nhận, giờ ở tương lai. Giao dịch đã xác nhận, hoặc đã có tài khoản nhận, không bị hỏi lại chỗ đó.
2. Không còn chỗ thiếu hoặc vụ đã có 3 câu hỏi thì không gọi AI.
3. Agent của thư viện (`orchestrator.choose_questions`) chọn hỏi gì và viết lời. Agent chỉ thấy số tiền, giờ, enum và id; không thấy chữ trong ảnh, họ tên hay số điện thoại.
4. AI lỗi, hết ngân sách hoặc quá 45 giây thì backend dùng câu mẫu do code viết cho tối đa 2 chỗ thiếu gấp nhất, `written_by = "rules"`. Luồng không bao giờ bị chặn.
5. Backend đếm câu trong DB: tối đa 3 câu cho cả vòng đời vụ (`sequence_no` 1 đến 3). Một trường của một giao dịch chỉ hỏi một lần.

Họ tên và số điện thoại người trình báo không còn là câu hỏi; dùng `PUT /cases/{case_id}/reporter`.

#### `GET /cases/{case_id}/follow-up-questions`

Response `200`:

```json
{
  "success": true,
  "data": {
    "items": [
      {
        "id": "7a0c...",
        "sequence_no": 1,
        "question": "Mã giao dịch của khoản 1.500.000đ lúc 14:20 là gì? Bạn điền vào hoặc gửi ảnh rõ hơn nhé.",
        "reason": "Ngân hàng cần mã giao dịch để tra soát.",
        "status": "pending",
        "answer": null,
        "answered_at": null,
        "target_field": "transaction_code",
        "transaction_ids": ["3f2b..."],
        "allow_upload": true,
        "written_by": "ai"
      }
    ]
  },
  "error": null,
  "meta": {"request_id": "req_01J..."}
}
```

| Trường | Ý nghĩa |
|---|---|
| `target_field` | Trường của giao dịch mà câu trả lời sẽ ghi vào, xem bảng dưới. `null` với câu hỏi cũ tạo trước bản này; câu đó chỉ bỏ qua được |
| `transaction_ids` | Id giao dịch trong `GET /review` mà câu hỏi nói tới |
| `allow_upload` | `true` thì giao diện cho gửi thêm ảnh thay cho trả lời. `false` với câu có/không |
| `written_by` | `ai` khi agent viết lời, `rules` khi dùng câu mẫu |
| `status` | `pending`, `answered` hoặc `skipped` |

#### `PUT /cases/{case_id}/follow-up-questions/{question_id}/answer`

```json
{
  "answer": {
    "value": "FT1234567890"
  }
}
```

`value` phải đúng kiểu của `target_field`:

| `target_field` | `value` | Backend ghi vào |
|---|---|---|
| `amount_vnd` | Số nguyên đồng, lớn hơn 0, ví dụ `1500000` | `amount_vnd` của giao dịch |
| `occurred_at` | Chuỗi ISO 8601 có múi giờ, ví dụ `"2026-11-29T14:20:00+07:00"` | `occurred_at` |
| `transaction_code` | Chuỗi 1 đến 100 ký tự | `transaction_code`; gợi ý mã cũ bị xóa |
| `bank_name` | Mã ngân hàng, ví dụ `"VCB"` (chữ in hoa hoặc số, 2 đến 20 ký tự) | `bank_name` |
| `counterparty_account` | `{"account_number": "970412345678", "bank_code": "VCB"}` | Tài khoản nhận của giao dịch (`counterparty_account_masked`) và một trường `recipient.account_number` đã xác nhận để in đơn |
| `direction` | `"outgoing"` hoặc `"incoming"` | `direction` |
| `role` | `true` hoặc `false` (có phải khoản thuộc vụ lừa không) | Chỉ lưu câu trả lời. Khoản không thuộc vụ thì người dùng không xác nhận giao dịch đó |

Giao dịch được sửa vẫn giữ `is_confirmed` như trước và tăng `version`. Trả lời lại đúng giá trị cũ trả `200`; giá trị khác hoặc câu đã bỏ qua trả `409 INVALID_CASE_STATE`.

Lỗi:

| Status | `code` | Khi nào |
|---|---|---|
| `422` | `FIELD_VALUE_INVALID` | `value` sai kiểu. `details[0].field = "answer.value"`, `details[0].code` ví dụ `AMOUNT_INVALID`, `DATETIME_TIMEZONE_REQUIRED`, `BANK_CODE_INVALID`, `ACCOUNT_INVALID`, `YES_NO_REQUIRED` |
| `422` | `VALIDATION_ERROR` | Body sai khuôn, ví dụ thiếu `answer` |
| `409` | `INVALID_CASE_STATE` | Câu đã trả lời bằng giá trị khác, đã bỏ qua, câu không có `target_field`, hoặc giao dịch của câu đã bị xóa (`details[0].code = "TRANSACTION_NOT_FOUND"`, người dùng bỏ qua câu này) |
| `404` | `RESOURCE_NOT_FOUND` | Không có câu này trong vụ |
| `404` | `CASE_NOT_FOUND` | Token sai, hết hạn hoặc của vụ khác |

#### `PUT /cases/{case_id}/follow-up-questions/{question_id}/skip`

Không body. Đặt `skipped`, `answered_at=now()`, chạy kiểm tra điều kiện confirm. Bỏ qua lại câu đã bỏ qua trả `200`; câu đã trả lời trả `409 INVALID_CASE_STATE`.

#### `PUT /cases/{case_id}/reporter`

Form thông tin người trình báo. Dùng case token. Gửi được ở mọi trạng thái trừ `closed`. Request:

```json
{
  "full_name": "Nguyễn Thị Lan",
  "phone": "0912 345 678",
  "address": "12 Lê Lợi, phường Bến Nghé, TP. Hồ Chí Minh",
  "date_of_birth": "1990-01-31",
  "id_number": "001190012345",
  "id_issued_on": "2021-06-01",
  "id_issued_by": "Cục Cảnh sát QLHC về TTXH"
}
```

| Trường | Bắt buộc | Quy tắc |
|---|---|---|
| `full_name` | Có | 1 đến 200 ký tự sau khi bỏ khoảng trắng hai đầu |
| `phone` | Có | Số Việt Nam `0...`, `84...` hoặc `+84...`, hoặc số quốc tế `+...`; lưu dạng `+84...` |
| `address` | Không | 1 đến 500 ký tự |
| `date_of_birth`, `id_issued_on` | Không | `YYYY-MM-DD`, từ năm 1900, không sau hôm nay (giờ Việt Nam). Ngày cấp không trước ngày sinh |
| `id_number` | Không | CMND 9 số hoặc CCCD 12 số; dấu cách, chấm, gạch được bỏ |
| `id_issued_by` | Không | 1 đến 150 ký tự |

PUT thay toàn bộ: trường không gửi hoặc `null` bị xóa. Mỗi trường được lưu thành trường đã xác nhận `victim.full_name`, `victim.phone`, `victim.address`, `victim.date_of_birth`, `victim.id_number`, `victim.id_issued_on`, `victim.id_issued_by`; giá trị cũ của cùng trường chuyển `rejected`. Gửi lại đúng giá trị cũ không tạo bản ghi mới. Không dùng chỗ của 3 câu hỏi.

Response `200`, `data` là giá trị đã chuẩn hóa:

```json
{
  "full_name": "Nguyễn Thị Lan",
  "phone": "+84912345678",
  "address": "12 Lê Lợi, phường Bến Nghé, TP. Hồ Chí Minh",
  "date_of_birth": "1990-01-31",
  "id_number": "001190012345",
  "id_issued_on": "2021-06-01",
  "id_issued_by": "Cục Cảnh sát QLHC về TTXH"
}
```

Lỗi:

| Status | `code` | Khi nào |
|---|---|---|
| `422` | `FIELD_VALUE_INVALID` | Giá trị sai. Mỗi trường sai một dòng `details`, `field` là tên trường trong body, `code` là `TEXT_LENGTH_INVALID`, `PHONE_INVALID`, `DATE_INVALID`, `DATE_IN_FUTURE`, `DATE_BEFORE_BIRTH` hoặc `ID_NUMBER_INVALID`. Không lưu gì |
| `422` | `VALIDATION_ERROR` | Thiếu `full_name` hoặc `phone`, sai kiểu, hoặc có trường lạ |
| `409` | `INVALID_CASE_STATE` | Vụ đã `closed` |
| `404` | `CASE_NOT_FOUND` | Token sai, hết hạn hoặc của vụ khác |

Đơn trình báo và đơn tra soát in thêm ngày sinh, số CCCD, ngày cấp, nơi cấp và địa chỉ khi có. Giá trị thư viện không nhận (ví dụ địa chỉ dài hơn 200 ký tự) bị bỏ, đơn in dòng chấm ở chỗ đó. Đơn tạo trước khi sửa form hiện `is_stale: true`.

#### `POST /cases/{case_id}/confirm`

Không body. Chỉ hợp lệ khi:

- không có question pending (còn câu pending thì vụ ở `needs_followup` và trả `409 INVALID_CASE_STATE`);
- đã có họ tên và số điện thoại người trình báo đã xác nhận (`PUT /reporter` hoặc xác nhận trường đọc được);
- không có conflict chưa xử lý.

Tài khoản nhận không còn bắt buộc. Chỉ giao dịch đã xác nhận được tính.

Response `200`. Trong cùng request, service chuyển case sang `confirmed`, tính timeline và action plan rồi chuyển `ready`. Thiếu dữ liệu trả `422 CASE_NOT_CONFIRMABLE`, mỗi chỗ thiếu một dòng `details`:

```json
"details": [
  {"field": "reporter.full_name", "code": "FIELD_REQUIRED", "message": "Cần nhập họ tên người trình báo."},
  {"field": "reporter.phone", "code": "FIELD_REQUIRED", "message": "Cần nhập số điện thoại người trình báo."},
  {"field": "victim.phone", "code": "FIELD_CONFLICT", "message": "Có nhiều giá trị khác nhau, cần chọn một giá trị."}
]
```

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

#### `POST /cases/{case_id}/transactions`

Nhập giao dịch bằng tay, kể cả khi chưa có ảnh hoặc bộ đọc lỗi. Dùng case token và `Idempotency-Key`.
Body cần `direction` (`outgoing` hoặc `incoming`), `amount_vnd` (số nguyên dương) và
`occurred_at` (ISO 8601 có múi giờ). Có thể gửi `transaction_code`, `bank_name`,
`counterparty_name` và `counterparty_account`. Trả `201`, `ETag`, `data.transaction` và
`data.totals`. Giao dịch vừa tạo là bản nháp. Dùng PATCH để xác nhận rồi chốt vụ qua `/confirm`.

#### `PATCH /cases/{case_id}/transactions/{transaction_id}`

Header `If-Match`. Cho sửa `direction`, `amount_vnd`, `occurred_at`, `transaction_code`, `bank_name`, `counterparty_name`, `counterparty_account`, `confirm`. `counterparty_account` được chuẩn hóa thành entity; số rõ không lưu trong `entities`.

Khi ảnh bổ sung làm rõ mã trên giao dịch đã xác nhận, `suggested_transaction_code` chứa mã đề xuất.
`transaction_code_evidence_id` trỏ đến ảnh có mã trong `source_images` của màn review.
Để nhận mã đề xuất, gửi lại trường `transaction_code` bằng PATCH. Chỉ mã đã nhận mới đi vào PDF.

Backend tính lại totals, urgent score, action plan và entity links. Client không gửi totals.

### 7. Action plan

Mỗi lần `POST /confirm`, backend lập kế hoạch bằng thư viện `giovang_agent` (code thuần, không gọi model), chỉ từ giao dịch đã xác nhận. Kế hoạch luôn có bốn việc bắt buộc: `stop_transfers`, `call_bank_hotline:<BANK>` cho từng ngân hàng đã dùng để chuyển đi, `keep_evidence`, `report_police`. Chứng cứ có ghi chú bill giả (`claimed_receipt`) thì thêm `check_real_balance`. Câu chữ và nguồn lấy từ tập kiến thức của thư viện.

Đồng bộ theo `rule_code`: việc đã có được giữ nguyên, kể cả nội dung và hạn; việc `done` hoặc `skipped` luôn được giữ; việc `pending` không còn trong kế hoạch mới bị xóa; việc mới được thêm.

#### `GET /cases/{case_id}/action-items`

Sắp theo `priority DESC, due_at ASC NULLS LAST`.

```json
{
  "success": true,
  "data": {
    "items": [
      {
        "id": "0d6f8a52-6f7e-4c39-9d4e-2a1b0c3d4e5f",
        "rule_code": "call_bank_hotline:VCB",
        "title": "Gọi tổng đài Vietcombank",
        "instructions": "Báo bị lừa đảo, đề nghị khóa thẻ, tra soát và tạm khóa các giao dịch đã chuyển. ... Tổng thiệt hại đã xác nhận: 6.440.000đ.",
        "priority": 89,
        "due_at": "2026-11-29T08:18:00Z",
        "status": "pending",
        "completed_at": null,
        "version": 1,
        "sources": [
          {
            "org": "Ngân hàng Nhà nước, Vụ Thanh toán (theo Báo Công đoàn Việt Nam)",
            "label": "Ngân hàng Nhà nước",
            "title": "Những việc cần làm ngay khi tài khoản ngân hàng có nguy cơ bị chiếm đoạt",
            "url": "https://congdoanvietnam.vn/...",
            "published": "01/12/2026"
          }
        ]
      }
    ]
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

| Trường | Ý nghĩa |
|---|---|
| `rule_code` | Id ổn định giữa các lần lập lại kế hoạch, ví dụ `stop_transfers`, `call_bank_hotline:VCB`, `check_real_balance`. Chưa biết ngân hàng thì là `call_bank_hotline:unknown`, tiêu đề "Gọi tổng đài ngân hàng của bạn". |
| `priority` | Từ 80 trở lên: "Làm ngay". 50 đến 79: "Trong hôm nay". Dưới 50: "Khi có thời gian". Trong một nhóm, số lớn hơn đứng trước. |
| `due_at` | Hạn có múi giờ. "Làm ngay": lần chuyển đi cuối cộng 30 phút khi còn trong giờ vàng, quá giờ vàng thì lúc lập cộng 30 phút. "Trong hôm nay": lúc lập cộng 24 giờ. "Khi có thời gian": `null`. |
| `sources` | Nguồn của lời khuyên, ít nhất một phần tử. `label` là tên ngắn để hiện, `org` là tên đầy đủ kèm báo đăng, `published` dạng `dd/mm/yyyy` hoặc rỗng. |

Ngân hàng lấy từ `bank_name` của giao dịch đã xác nhận: mã như `VCB`, `TCB` (không phân biệt hoa thường) hoặc tên hiển thị như `Vietcombank`. Giao dịch đã xác nhận có số tiền trên 100.000.000.000 VND (giới hạn của thư viện) làm `POST /confirm` trả `422 FIELD_VALUE_INVALID` với `details[0].field = "transaction"`, không ghi gì.

#### `PATCH /cases/{case_id}/action-items/{item_id}`

```json
{"status": "done"}
```

Chỉ nhận `done` hoặc `skipped`; backend đặt `completed_at`. Không cho client sửa title, instructions, priority hoặc due date.

#### `PUT /cases/{case_id}/narrative`

Case token. Giới hạn tần suất như endpoint công khai. Lời kể của người dùng giúp AI chọn thêm việc hợp với vụ.

```json
{"content": "Người tự xưng công an gọi qua Zalo, bảo tôi chuyển tiền vào tài khoản an toàn. Họ vẫn đang nhắn cho tôi."}
```

- `content`: 1 đến 5.000 ký tự. Lưu thành trường đã xác nhận `incident.summary`, thay giá trị cũ; mục "Diễn biến sự việc" của đơn trình báo dùng nội dung này.
- Case `ready`: thư viện agent phân tích lời kể (chỉ giữ dữ kiện dạng enum) và chọn thêm việc từ tập kiến thức có nguồn. Kế hoạch được đồng bộ như khi xác nhận vụ. Lời gọi model nằm ngoài transaction, thường mất 10-40 giây, tối đa `AI_AGENT_TIMEOUT_SECONDS` (mặc định 90).
- Case chưa `ready`: chỉ lưu lời kể, trả hai danh sách rỗng.
- Case `closed`: `409 INVALID_CASE_STATE`. Giao dịch đã xác nhận đổi trong lúc AI đang lập kế hoạch: `409 STALE_RESOURCE`, kế hoạch cũ giữ nguyên.

Response `200`:

```json
{
  "success": true,
  "data": {
    "items": [],
    "activity": ["Đang đọc lời kể của bạn", "Agent đang xem lại vụ việc"],
    "planned_by": "ai"
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

| Trường | Ý nghĩa |
|---|---|
| `items` | Danh sách việc sau khi lập lại, cùng khuôn và thứ tự với `GET /action-items`. |
| `activity` | Các dòng "AI đã làm gì", chỉ để hiển thị. |
| `planned_by` | `ai`: model đã đọc lời kể và lập kế hoạch. `rules`: model không trả lời được (thiếu khóa, hết ngân sách, lỗi mạng, quá thời gian), kế hoạch là 4 việc bắt buộc do code lập. `null` khi case chưa `ready`. |

### 8. Documents

#### `POST /cases/{case_id}/documents`

Header `Idempotency-Key`.

```json
{
  "document_types": ["trace_request", "statement", "evidence_index"]
}
```

Chỉ case `ready`. Tạo đồng bộ trong MVP và trả `201`. Mỗi ngân hàng xuất hiện trong giao dịch confirmed có một `trace_request`. `statement` và `evidence_index` mỗi loại một file.

Bố cục do thư viện `giovang_agent` dựng bằng code, không gọi model:

- `statement`: đơn trình báo gửi công an (quốc hiệu, kính gửi, người trình báo, thông tin đối tượng, diễn biến, bảng giao dịch, số tiền bằng chữ, đề nghị, cam đoan, chỗ ký). Mục diễn biến là lời kể đã xác nhận (`incident.summary`); chưa có thì dùng câu mẫu viết từ giao dịch đã xác nhận.
- `trace_request`: đơn đề nghị tra soát theo bố cục Mẫu 08/TKTC, chỉ gồm các lần chuyển đi qua ngân hàng đó. Ngân hàng không nhận ra được (không có trong danh sách mã của thư viện) dùng bố cục cũ của backend.
- Có đúng một tài khoản nhận đã xác nhận thì tài khoản đó được ghi vào từng lần chuyển đi; nhiều tài khoản thì chỉ liệt kê trong mục thông tin đối tượng.
- Thông tin chưa có (CCCD, ngày sinh, nơi nộp đơn, số tài khoản của nạn nhân) in dòng chấm để người dùng viết tay.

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

Kết quả do thư viện `giovang_agent` tính: model phân loại tin nhắn, kết quả không thấp hơn 4 luật sàn của thư viện. Khi không gọi được model (thiếu khóa, hết ngân sách kiểm tra tin `SCAM_CHECK_DAILY_BUDGET_USD`, lỗi mạng, quá tải, một lần gọi chờ quá `AI_CHECKER_TIMEOUT_SECONDS` trừ 5 giây), thư viện chỉ dùng luật sàn, response có `checked_by = "rules"` và backend ghi một dòng log cảnh báo (không có nội dung tin). Endpoint vẫn trả `200`. Thường mất 5-10 giây khi có model.

Response:

```json
{
  "success": true,
  "data": {
    "risk_level": "high",
    "matched_patterns": ["WITHDRAWAL_FEE"],
    "reasons": ["Đòi nộp phí để rút tiền"],
    "recommended_actions": ["Tin này có dấu hiệu lừa đảo. Bạn đừng nộp thêm bất kỳ khoản phí nào. ..."],
    "wrong_transfer_guidance": null,
    "disclaimer": "Đây là cảnh báo rủi ro, không phải kết luận pháp lý.",
    "advice": "Tin này có dấu hiệu lừa đảo. Bạn đừng nộp thêm bất kỳ khoản phí nào. ...",
    "categories": ["withdrawal_fee"],
    "guidance": [],
    "sources": [
      {
        "org": "Công an TP.HCM (theo Tuổi Trẻ)",
        "label": "Công an TP.HCM",
        "title": "...",
        "url": "https://tuoitre.vn/...",
        "published": "09/10/2026"
      }
    ],
    "checked_by": "ai"
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

| Trường | Ý nghĩa |
|---|---|
| `risk_level` | `low`, `medium`, `high`. `low` không có nghĩa là an toàn; luôn hiện `disclaimer`. |
| `matched_patterns` | Mã cũ cho client cũ: `WITHDRAWAL_FEE`, `RECOVERY_SERVICE_FEE`, `WRONG_TRANSFER_REDIRECT`, `OTP_OR_PASSWORD_REQUEST`, `IMPERSONATION`, `URGENCY_PRESSURE`. |
| `categories` | `withdrawal_fee`, `recovery_service`, `refund_other_account`, `impersonation`, `otp_or_credentials`, `phishing_link`, `fake_loan`, `prize`, `task_or_job`, `investment`, `shopping`, `other` (không hiện nhãn cho `other`). `reasons` là nhãn tiếng Việt của các mục này. |
| `advice` | Lời khuyên ngắn, chỉ dựa trên tập kiến thức có nguồn. Chữ thường, không render HTML. `recommended_actions` chứa cùng câu này. |
| `guidance` | 4 bước cố định cho tin "chuyển nhầm, hoàn sang tài khoản khác" (US-08), rỗng nếu không phải. `wrong_transfer_guidance` là các bước này nối bằng xuống dòng. |
| `sources` | Nguồn của lời khuyên và hướng dẫn. |
| `checked_by` | `ai`: model đã phân loại. `rules`: không gọi được model, chỉ có luật sàn của thư viện, độ phủ thấp hơn nhiều. Client nên hiện "Chưa kiểm tra được bằng AI, kết quả chỉ dựa trên các mẫu lừa đảo phổ biến". |

#### `POST /scam-checks/image`

Không lưu ảnh, không lưu request/response. Giới hạn tần suất riêng (`safety:scam-check-image`). Multipart, một trường `file`: PNG hoặc JPEG, tối đa 5 MiB, kiểm magic bytes. `data` cùng khuôn với `POST /scam-checks/message`.

| Lỗi | Khi nào |
|---|---|
| `413 FILE_TOO_LARGE` | Ảnh trên 5 MiB. Thân request trên 5,5 MiB bị chặn trước với `413 REQUEST_TOO_LARGE`. |
| `415 UNSUPPORTED_MEDIA_TYPE` | Không phải PNG hoặc JPEG, hoặc ảnh hỏng. |
| `422 VALIDATION_ERROR` | Thiếu trường `file`. |

Không gọi được model thì thư viện không đọc được chữ trong ảnh: kết quả `medium`, `checked_by = "rules"`, lời khuyên nhắc người dùng dán chữ của tin nhắn vào `POST /scam-checks/message`.

## Synchronous processing, storage, and privacy

### 1. Mô hình xử lý

`POST /cases/{case_id}/processing` xử lý evidence và trả case view hoàn chỉnh trong cùng request.

Luồng:

1. Transaction thứ nhất, không khóa: xác thực case token, kiểm tra trạng thái và `Idempotency-Key`, lấy evidence `pending` và ảnh, văn bản đã `processed` làm bối cảnh.
2. Ngoài transaction: đọc file từ storage, gọi vision reader cách ly một lần cho cả lô ảnh và văn bản (thư viện chạy trên pool luồng riêng `AI_MAX_CONCURRENCY`).
3. Validate và sanitize JSON output.
4. Transaction thứ hai, khóa case: kiểm tra evidence không đổi, ghi extracted fields, transactions và ghi chú bill giả, cập nhật case status. Chép giao dịch, chứng cứ và câu hỏi hiện có để chọn câu hỏi.
5. Ngoài transaction: agent chọn câu hỏi (tối đa 45 giây), lỗi thì dùng câu mẫu.
6. Transaction thứ ba, khóa case: đếm lại câu hỏi trong DB, bỏ câu trỏ tới giao dịch không còn, ghi tối đa đủ 3 câu, cập nhật case status, ghi kết quả idempotency.
7. Commit transaction và trả shared response envelope.

Không giữ khóa DB trong lúc chờ model. Hai request đồng thời cho cùng case: request ghi sau thấy evidence đã đổi và trả `409 INVALID_CASE_STATE`, hoặc trả lại kết quả cũ nếu cùng `Idempotency-Key`. Retry chỉ xử lý evidence có trạng thái phù hợp và phải idempotent.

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
| Model timeout khi đọc ảnh | `503 MODEL_UNAVAILABLE`; transaction không commit output dở dang |
| Model lỗi khi đọc lô chỉ có văn bản | `200`; văn bản lọc bằng code, một dòng log cảnh báo |
| Model lỗi, hết ngân sách hoặc quá 45 giây khi chọn câu hỏi | `200`; câu mẫu do code viết (`written_by = "rules"`), một dòng log cảnh báo |
| JSON model sai schema | `422 FIELD_VALUE_INVALID`; không đưa output sang runtime agent |
| Storage upload lỗi | `503 STORAGE_UNAVAILABLE`; không insert evidence |
| DB insert lỗi sau upload | Xóa object vừa upload rồi re-raise exception chuẩn |
| Storage delete lỗi | Giữ DB, trả `503 STORAGE_DELETE_FAILED` |
| PDF render lỗi | Không insert metadata và xóa partial object |

Mọi lỗi đi qua global exception handlers và dùng cùng response envelope.
