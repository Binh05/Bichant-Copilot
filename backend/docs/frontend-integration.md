# Tích hợp frontend với backend Giờ Vàng

Tài liệu này bám theo router, schema và config trong worktree hackathon hiện tại. Contract chi tiết theo feature nằm tại [docs/api/README.md](api/README.md).

FastAPI cố ý tắt OpenAPI, Swagger UI và ReDoc. `/openapi.json`, `/docs` và `/redoc` không phải nguồn contract. Frontend không nên sinh client từ runtime API; dùng tài liệu trong `docs/api/` và các kiểu tối thiểu bên dưới.

## 1. Địa chỉ API

- Business API: `${API_ORIGIN}/api/v1`.
- Signed file: URL do backend trả, thường có dạng `${API_ORIGIN}/api/v1/files/{token}`.
- Liveness: `${API_ORIGIN}/health/live`.
- Readiness: `${API_ORIGIN}/health/ready`.
- Route `/`, `/health/live` và `/health/ready` không nằm dưới `/api/v1`.

Ví dụ local:

```text
API_ORIGIN=http://localhost:8000
API_BASE=http://localhost:8000/api/v1
```

Frontend nên cấu hình riêng `API_ORIGIN`, không hard-code host production.

## 2. Envelope và request ID

Mọi response JSON thành công hoặc lỗi có đúng bốn trường gốc:

```ts
export type ErrorDetail = {
  field: string | null;
  code: string;
  message: string;
};

export type ApiSuccess<T> = {
  success: true;
  data: T;
  error: null;
  meta: { request_id: string };
};

export type ApiFailure = {
  success: false;
  data: null;
  error: {
    code: string;
    message: string;
    details: ErrorDetail[];
  };
  meta: { request_id: string };
};

export type ApiEnvelope<T> = ApiSuccess<T> | ApiFailure;
```

Backend luôn trả `X-Request-ID`, cùng giá trị với `meta.request_id`. Frontend có thể gửi `X-Request-ID` gồm 8–128 ký tự theo mẫu `[A-Za-z0-9._:-]`; giá trị sai định dạng sẽ được thay bằng ID mới. Khi báo lỗi, lưu `status`, `error.code` và `meta.request_id`, nhưng không lưu token, nội dung chứng cứ hoặc signed URL.

Response JSON dùng `Content-Type: application/json`. Response từ signed file URL là bytes với MIME tương ứng, không dùng envelope và không đi qua JSON helper.

## 3. CORS

Backend chỉ bật CORS khi `CORS_ALLOWED_ORIGINS` có ít nhất một origin, ví dụ:

```dotenv
CORS_ALLOWED_ORIGINS=["http://localhost:5173"]
```

Contract CORS hiện tại:

- origin phải khớp chính xác; wildcard `*` bị từ chối;
- `allow_credentials=false`; backend không dùng cookie auth, frontend dùng `credentials: "omit"`;
- method được phép: `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`;
- request header được phép: `Authorization`, `Content-Type`, `Idempotency-Key`, `If-Match`, `X-Request-ID`;
- response header frontend đọc được: `X-Request-ID`, `ETag`, `Retry-After`.

`X-API-Key` hiện không nằm trong CORS allowlist. Vì vậy browser khác origin không gọi trực tiếp partner API. Flow ví mô phỏng phải gọi qua BFF/server-side giữ partner key, hoặc dùng reverse proxy cùng origin. Không nhúng partner key lâu dài vào bundle frontend.

Nếu `CORS_ALLOWED_ORIGINS` rỗng, browser chỉ gọi được qua cùng origin hoặc reverse proxy.

## 4. Xác thực

| Actor | Header | Phạm vi |
|---|---|---|
| Public | Không có | checklist, scam check, tạo case, gửi appeal |
| Nạn nhân/người hỗ trợ | `Authorization: Bearer gv_case_...` | đúng case và toàn bộ child resource của case |
| Staff console | `Authorization: Bearer <staff_token>` | scope `console:read` |
| Staff risk review | `Authorization: Bearer <staff_token>` | scope `risk:review` |
| Staff appeal review | `Authorization: Bearer <staff_token>` | scope `appeal:review` |
| Partner | `X-API-Key: <partner_api_key>` | scope `risk:check` |

Quy tắc case token:

- `POST /cases` trả token đúng một lần.
- UUID `case_id` không phải credential.
- Không đưa token vào URL, query, log, analytics hoặc error tracker.
- Nên giữ token trong memory hoặc `sessionStorage`; không đồng bộ qua dịch vụ analytics.
- Case hết hạn sau 24 giờ. Token sai, case hết hạn và case không tồn tại đều được che thành `404 CASE_NOT_FOUND` sau bước xác thực token.
- MVP không có khôi phục token.

Staff token và partner key là hai credential khác nhau. Partner key không có quyền xem case, evidence hoặc console.

## 5. Idempotency

Các endpoint sau bắt buộc có `Idempotency-Key`:

- `POST /cases`;
- `POST /cases/{case_id}/processing`;
- `POST /cases/{case_id}/documents`;
- `POST /console/risk-flags`;
- `POST /appeals`.

Key phải gồm 8–128 ký tự ASCII theo mẫu `[A-Za-z0-9._:-]`. `crypto.randomUUID()` là giá trị hợp lệ. Giữ nguyên key khi retry cùng endpoint và cùng body; đổi key khi bắt đầu một thao tác nghiệp vụ mới. Cùng key nhưng body khác trả `409 IDEMPOTENCY_KEY_REUSED`.

Ngoại lệ bảo mật của `POST /cases`:

- request đầu tiên thành công trả `201` và `access_token`;
- replay cùng key, kể cả body giống hệt, trả `409 IDEMPOTENCY_KEY_REUSED`;
- backend không phát lại response cũ và không trả lại token.

Frontend không tự động retry `POST /cases`. Nếu kết nối đứt trước khi nhận `201`, token không thể khôi phục; cho người dùng tạo case mới với key mới. Case mồ côi sẽ được cleanup theo thời hạn 24 giờ.

Các endpoint idempotent còn lại trả lại dữ liệu nghiệp vụ đã ghi khi key và body giống nhau.

## 6. ETag và cập nhật đồng thời

Các mutation sau bắt buộc có `If-Match`:

- `PATCH /cases/{case_id}/fields/{field_id}`;
- `PATCH /cases/{case_id}/transactions/{transaction_id}`;
- `PATCH /cases/{case_id}/action-items/{item_id}`;
- approve, reject hoặc revoke risk flag;
- resolve hoặc reject appeal.

Field, transaction và action item có `version: number`. Tạo header từ version:

```ts
const ifMatch = `"${resource.version}"`;
```

Risk flag và appeal có `etag: string`; gửi lại đúng chuỗi này. Mutation thành công trả `ETag` mới trong response header; risk flag và appeal cũng trả `etag` trong body.

- Thiếu `If-Match`: `400 INVALID_REQUEST`.
- Version cũ: `409 STALE_RESOURCE`; tải lại resource rồi yêu cầu người dùng áp dụng thay đổi lại.

## 7. Bảng endpoint theo màn hình và flow

Ký hiệu auth: `P` public, `C` case token, `S:c` staff `console:read`, `S:r` staff `risk:review`, `S:a` staff `appeal:review`, `K` partner key.

### 7.1 Khẩn cấp, kiểm tra tin nhắn và case

| Màn hình/flow | Endpoint | Auth | Request tối thiểu | `data` thành công |
|---|---|---:|---|---|
| Checklist khẩn cấp | `GET /emergency-checklist?scenario=scam_transfer` | P | `scenario` tùy chọn: `scam_transfer` hoặc `wrong_transfer` | `{items: ChecklistItem[]}` |
| Kiểm tra tin nhắn | `POST /scam-checks/message` | P | `{content, context?}`; `content` 1..10.000 ký tự | risk level, pattern, lý do, hành động, disclaimer, `advice`, `categories`, `guidance`, `sources`, `checked_by` |
| Kiểm tra ảnh chụp tin nhắn | `POST /scam-checks/image` | P | multipart, một field `file` (PNG/JPEG, tối đa 5 MiB) | cùng khuôn với kiểm tra tin nhắn |
| Tạo case | `POST /cases` | P | `Idempotency-Key` và `{reporter_role, helper_info?, consent}` | `{case, access_token}`; `201` |
| Tổng quan case | `GET /cases/{case_id}` | C | Không body | status, progress, `urgent_score`, expiry, allowed actions |
| Xóa case | `DELETE /cases/{case_id}` | C | Không body | `{deleted: true}` |

### 7.2 Chứng cứ và xử lý

| Màn hình/flow | Endpoint | Auth | Request tối thiểu | `data` thành công |
|---|---|---:|---|---|
| Upload ảnh | `POST /cases/{case_id}/evidence/images` | C | multipart, field lặp `files` | `{created, duplicates, remaining_image_slots}`; `201` |
| Thêm nội dung text | `POST /cases/{case_id}/evidence/text` | C | `{content}` | một `Evidence`; `201` |
| Danh sách chứng cứ | `GET /cases/{case_id}/evidence` | C | query tùy chọn `include=text_content` | `{items: Evidence[]}` |
| Xem nguồn | `GET /cases/{case_id}/evidence/{evidence_id}/content` | C | Không body | text trực tiếp hoặc metadata signed URL |
| Xóa chứng cứ | `DELETE /cases/{case_id}/evidence/{evidence_id}` | C | Không body | `{deleted: true}` |
| Thử lại chứng cứ lỗi | `POST /cases/{case_id}/evidence/{evidence_id}/retry` | C | Không body | `Evidence` sau khi xử lý xong |
| Chạy xử lý | `POST /cases/{case_id}/processing` | C | `Idempotency-Key`, không body | summary xử lý cuối cùng, gồm `failed_evidence_count` và `pending_question_count`; `200`. Mất 20-90 giây, tối đa khoảng 165 giây |

### 7.3 Review, xác nhận và kết quả

| Màn hình/flow | Endpoint | Auth | Request tối thiểu | `data` thành công |
|---|---|---:|---|---|
| Review | `GET /cases/{case_id}/review` | C | Không body | fields, transactions, conflicts, required keys, source images, `notes` (cảnh báo bill giả) |
| Xác nhận/từ chối field | `PATCH /cases/{case_id}/fields/{field_id}` | C | `If-Match`; `{action, confirmed_value?}` | field và version mới |
| Câu hỏi bổ sung | `GET /cases/{case_id}/follow-up-questions` | C | Không body | `{items: Question[]}`, tối đa 3 câu |
| Trả lời câu hỏi | `PUT /cases/{case_id}/follow-up-questions/{question_id}/answer` | C | `{answer: {value}}`, kiểu `value` theo `target_field` | question đã cập nhật; giá trị được ghi vào giao dịch |
| Bỏ qua câu hỏi | `PUT /cases/{case_id}/follow-up-questions/{question_id}/skip` | C | Không body | question đã cập nhật |
| Thông tin người trình báo | `PUT /cases/{case_id}/reporter` | C | `{full_name, phone, address?, date_of_birth?, id_number?, id_issued_on?, id_issued_by?}` | giá trị đã chuẩn hóa; `200` |
| Chốt hồ sơ | `POST /cases/{case_id}/confirm` | C | Không body | case `ready`, totals, số action item |
| Timeline | `GET /cases/{case_id}/timeline` | C | Không body | transactions và totals VND |
| Nhập giao dịch bằng tay | `POST /cases/{case_id}/transactions` | C | `Idempotency-Key`; chiều tiền, số tiền VND, thời điểm có múi giờ | `201`, bản nháp và totals hiện tại |
| Sửa/xác nhận giao dịch | `PATCH /cases/{case_id}/transactions/{transaction_id}` | C | `If-Match`; các field thay đổi | transaction và totals mới |
| Kế hoạch hành động | `GET /cases/{case_id}/action-items` | C | Không body | `{items: ActionItem[]}`, mỗi việc có `sources` và `due_at` |
| Hoàn tất/bỏ qua hành động | `PATCH /cases/{case_id}/action-items/{item_id}` | C | `If-Match`; `{status: "done" | "skipped"}` | action item mới |
| Kể thêm để AI gợi ý việc | `PUT /cases/{case_id}/narrative` | C | `{content}` 1..5.000 ký tự | `{items: ActionItem[], activity: string[], planned_by}`. Mất 10-40 giây, tối đa 90 giây |
| Tạo tài liệu | `POST /cases/{case_id}/documents` | C | `Idempotency-Key`; `{document_types}` | `{items: Document[]}`; `201` |
| Danh sách tài liệu | `GET /cases/{case_id}/documents` | C | Không body | `{items: Document[]}` |
| Mở PDF | `GET /cases/{case_id}/documents/{document_id}/content` | C | Không body | signed URL, expiry, MIME, disclaimer |

### 7.4 Staff console

| Màn hình/flow | Endpoint | Auth | Request tối thiểu | `data` thành công |
|---|---|---:|---|---|
| Queue | `GET /console/cases` | S:c | `status?`, `min_urgent_score?`, `cursor?`, `limit=1..100` | `{items, next_cursor}` |
| Case masked | `GET /console/cases/{case_id}` | S:c | Không body | totals, timeline, entities masked, action progress, score/version |
| Đồ thị component | `GET /console/cases/{case_id}/component` | S:c | Không body | cases, entities, edges, `component_version` |
| Brief | `POST /console/cases/{case_id}/component/brief` | S:c | `{component_version}` | `ComponentBrief` ở mục 9: facts do code tính, đoạn tóm tắt, đề nghị theo ngân hàng, `drafted_by`; có thể mất tới 45 giây |
| Danh sách risk flag | `GET /console/risk-flags` | S:r | `status?`, `risk_level?`, `cursor?`, `limit?` | `{items, next_cursor}` |
| Tạo risk flag | `POST /console/risk-flags` | S:r | `Idempotency-Key`; entity, risk, reasons, component version | risk flag `pending`; `201` |
| Duyệt risk flag | `POST /console/risk-flags/{flag_id}/approve` | S:r | `If-Match`; `{review_note?}` | risk flag `approved` |
| Từ chối risk flag | `POST /console/risk-flags/{flag_id}/reject` | S:r | `If-Match`; `{reason}` | risk flag `rejected` |
| Thu hồi risk flag | `POST /console/risk-flags/{flag_id}/revoke` | S:r | `If-Match`; `{reason}` | risk flag `revoked` |
| Danh sách appeal | `GET /console/appeals` | S:a | `status?`, `cursor?`, `limit?` | `{items, next_cursor}` |
| Chấp nhận appeal | `POST /console/appeals/{appeal_id}/resolve` | S:a | `If-Match`; `{resolution_note}` | appeal và flag bị thu hồi nếu còn approved |
| Từ chối appeal | `POST /console/appeals/{appeal_id}/reject` | S:a | `If-Match`; `{resolution_note}` | appeal `rejected` |

Queue mặc định loại case `closed`. Thứ tự cố định là `urgent_score DESC`, `incident_at ASC NULLS LAST`, `created_at ASC`, `case_id ASC`. Cursor là opaque, không tự giải mã hoặc sửa.

Màn brief:

- Gửi `component_version` vừa nhận từ `GET /component`. Đặt timeout phía client khoảng 60 giây; backend chờ model tối đa 45 giây.
- Hiện `paragraphs` thành từng đoạn. Con số lấy từ `facts`, không tự tính lại.
- Mỗi phần tử `requests` là một đề nghị gửi một ngân hàng: hiện `paragraphs` rồi danh sách `identifiers` (chỉ có giá trị đã che). `entity_id` khớp với `entities` của component, dùng để tô node trên đồ thị hoặc mở form tạo risk flag. `requests` rỗng khi component không có tài khoản nhận; khi đó chỉ hiện `coordination_draft`.
- `drafted_by = "template"` nghĩa là AI không viết được và đây là câu mẫu. Nên hiện "AI chưa soạn được, đây là bản mẫu. Bạn có thể thử lại."
- Luôn ghi rõ đây là bản nháp cần nhân viên duyệt (`requires_staff_review = true`). API không gửi gì ra ngoài.
- `409 STALE_COMPONENT`: đồ thị đã đổi, có thể trong lúc AI đang soạn. Tải lại component rồi gửi lại.

### 7.5 Partner, ví mô phỏng và appeal công khai

| Màn hình/flow | Endpoint | Auth | Request tối thiểu | `data` thành công |
|---|---|---:|---|---|
| Kiểm tra tài khoản nhận | `POST /risk-checks/accounts` | K | `{account_number, bank_code}` | match, risk, decision, public reasons, appeal reference |
| Gửi appeal | `POST /appeals` | P | `Idempotency-Key`; `{appeal_reference, contact_email, statement}` | receipt appeal; `201` |

Chỉ risk flag đã được staff duyệt mới xuất hiện trong partner response. `decision=no_match` nghĩa là chưa có cảnh báo hiện hành, không có nghĩa tài khoản an toàn.

## 8. Payload và response tối thiểu cho victim flow

### 8.1 Tạo case

Nạn nhân tự khai:

```http
POST /api/v1/cases
Content-Type: application/json
Idempotency-Key: 1d43e680-9fb2-4d2c-8c31-6571c20945de
```

```json
{
  "reporter_role": "victim",
  "consent": {
    "accepted": true,
    "version": "hackathon-v1"
  }
}
```

Người hỗ trợ khai thay phải có `helper_info`:

```json
{
  "reporter_role": "helper",
  "helper_info": {
    "name": "Người hỗ trợ",
    "relationship": "người thân",
    "contact": "kênh liên hệ tùy chọn"
  },
  "consent": {
    "accepted": true,
    "version": "hackathon-v1"
  }
}
```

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
    "access_token": "gv_case_<one-time-token>"
  },
  "error": null,
  "meta": {"request_id": "req_..."}
}
```

`accepted=false` trả `422 CONSENT_REQUIRED`.

### 8.2 Upload ảnh

Field multipart phải tên chính xác là `files` và có thể lặp:

```ts
const form = new FormData();
for (const file of selectedFiles) {
  form.append("files", file, file.name);
}

await apiFetch<ImageUploadResult>(`/cases/${caseId}/evidence/images`, {
  method: "POST",
  caseToken,
  form,
});
```

Không tự đặt `Content-Type`; browser phải tự thêm multipart boundary. Browser cũng tự gửi `Content-Length`; proxy phải giữ header này vì upload endpoint hiện yêu cầu độ dài khai báo.

Giới hạn thực tế:

- chỉ PNG và JPEG theo magic bytes, không tin extension hoặc MIME client;
- tối đa 10 ảnh cho một case;
- tối đa 5 MiB cho mỗi ảnh;
- tối đa 20.000 pixel mỗi chiều và 40 triệu pixel;
- tên file sau sanitize tối đa 255 ký tự;
- tổng multipart tối đa 51 MiB;
- nếu một file sai, toàn request thất bại;
- ảnh trùng SHA-256 nằm trong `duplicates`, không tạo resource mới.

```ts
type Evidence = {
  id: string;
  evidence_type: "image" | "text";
  original_filename: string | null;
  mime_type: string;
  size_bytes: number;
  processing_status: "pending" | "processing" | "processed" | "failed";
  error_code: string | null;
  created_at: string;
  content_text?: string | null;
};

type ImageUploadResult = {
  created: Evidence[];
  duplicates: Evidence[];
  remaining_image_slots: number;
};
```

Text evidence dùng `{ "content": "..." }`, tối đa 100 KiB UTF-8 sau làm sạch. JSON request route này bị chặn ở 110 KiB.

### 8.3 Xử lý đồng bộ

```http
POST /api/v1/cases/{case_id}/processing
Authorization: Bearer gv_case_...
Idempotency-Key: 2657666e-9f0a-402c-91ad-d6d1e25e4219
```

Không gửi body. Request chờ đọc toàn bộ evidence pending và chỉ trả khi xử lý đã hoàn tất hoặc thất bại:

```json
{
  "success": true,
  "data": {
    "case_id": "0b7f4b5c-5d89-4d26-87bb-7df33c0633df",
    "status": "needs_review",
    "processed_evidence_count": 2,
    "field_count": 8,
    "pending_question_count": 1,
    "failed_evidence_count": 0
  },
  "error": null,
  "meta": {"request_id": "req_..."}
}
```

Backend không có event, queue, SSE, WebSocket hoặc progress polling. Frontend hiển thị loading cho chính request này. AI đọc mọi ảnh và văn bản dán trong một lần gọi (tối đa 120 giây), rồi agent chọn câu hỏi bổ sung (tối đa 45 giây), nên request thường mất 20-90 giây. Đặt timeout phía client 180 giây. Sau `200`, gọi `GET /review` và `GET /follow-up-questions`. Khi timeout mạng, retry cùng `Idempotency-Key`.

- Văn bản dán (ví dụ tin nhắn SMS biến động số dư) giờ được AI đọc và có thể thành giao dịch trong `GET /review`, với `evidence_id` là id của văn bản. Số điện thoại và link trong văn bản vẫn được lọc thành trường như trước. Văn bản không có `source_images`; mở nội dung qua `GET /evidence/{id}/content`.

- `failed_evidence_count > 0`: một số ảnh hỏng hoặc không đọc được, có `processing_status = "failed"` trong `GET /evidence`. Nhắc người dùng chụp lại; các ảnh khác vẫn được đọc.
- `503 MODEL_UNAVAILABLE`: AI tạm thời không dùng được, không có gì được ghi. Cho người dùng thử lại sau với `Idempotency-Key` mới.

### 8.4 Review

`GET /review` trả cấu trúc tối thiểu:

```ts
type ReviewData = {
  fields: Array<{
    id: string;
    evidence_id: string | null;
    field_key: string;
    raw_value: unknown;
    confidence: number | null;
    status: "extracted" | "confirmed" | "rejected" | "conflict";
    confirmed_value: unknown | null;
    confirmed_at: string | null;
    version: number;
  }>;
  transactions: Array<{
    id: string;
    evidence_id: string | null;
    direction: "outgoing" | "incoming";
    amount_vnd: number;
    occurred_at: string;
    transaction_code: string | null;
    bank_name: string | null;
    counterparty_name: string | null;
    counterparty_account_masked: string | null;
    is_confirmed: boolean;
    version: number;
  }>;
  conflicts: Array<{field_key: string; field_ids: string[]}>;
  required_field_keys: string[];
  source_images: Array<{
    evidence_id: string;
    url: string;
    expires_at: string;
    expires_in_seconds: number;
  }>;
  notes: Array<{
    evidence_id: string;
    kind: "claimed_receipt";
    message: string;
  }>;
};
```

`raw_value` và `confidence` là gợi ý chưa tin cậy. UI phải yêu cầu người dùng xác nhận hoặc sửa.

`notes` là cảnh báo do code viết, ví dụ "Ảnh biên lai 12.000.000 đ trong tin nhắn có thể là bill giả, chưa tính vào thiệt hại." Hiện khung vàng phía trên danh sách giao dịch, kèm ảnh `source_images` cùng `evidence_id`. Khoản trong bill giả không thành giao dịch.

Xác nhận giữ nguyên giá trị trích xuất:

```http
PATCH /api/v1/cases/{case_id}/fields/{field_id}
If-Match: "1"
```

```json
{"action": "confirm"}
```

Xác nhận với giá trị đã sửa:

```json
{
  "action": "confirm",
  "confirmed_value": {
    "account_number": "970412345678",
    "bank_code": "VCB"
  }
}
```

Từ chối:

```json
{"action": "reject"}
```

`required_field_keys` giờ là `["victim.full_name", "victim.phone"]`. Hai trường này nhập bằng form người trình báo (mục 8.4b), không còn là câu hỏi.

### 8.4a Câu hỏi bổ sung

Sau `POST /processing`, agent chọn tối đa 3 câu cho cả vụ, mỗi câu hỏi về một trường của một giao dịch. AI lỗi thì backend dùng câu mẫu, nên luôn hiện được câu hỏi khi còn chỗ thiếu.

```ts
type Question = {
  id: string;
  sequence_no: 1 | 2 | 3;
  question: string;
  reason: string;
  status: "pending" | "answered" | "skipped";
  answer: {value: unknown} | null;
  answered_at: string | null;
  target_field:
    | "amount_vnd"
    | "occurred_at"
    | "transaction_code"
    | "bank_name"
    | "counterparty_account"
    | "direction"
    | "role"
    | null;
  transaction_ids: string[];
  allow_upload: boolean;
  written_by: "ai" | "rules";
};
```

Cách hiện:

- Hiện `question` làm câu hỏi và `reason` bằng chữ nhỏ bên dưới. Không hiện `target_field` hay `written_by` cho người dùng.
- Đặt ô nhập theo `target_field`, đánh dấu giao dịch có id trong `transaction_ids` ở danh sách giao dịch.
- `allow_upload = true` thì có thêm nút "Gửi ảnh rõ hơn": tải ảnh lên rồi gọi `POST /processing` với key mới; câu cũ vẫn `pending` cho tới khi trả lời hoặc bỏ qua.
- `target_field = "role"` thì chỉ hiện hai nút "Có" và "Không".
- `target_field = null` là câu tạo trước bản này: chỉ hiện nút "Bỏ qua".

Trả lời, `value` theo `target_field`:

| `target_field` | Ô nhập | `value` gửi lên |
|---|---|---|
| `amount_vnd` | Số tiền | `1500000` (số nguyên) |
| `occurred_at` | Ngày và giờ | `"2026-11-29T14:20:00+07:00"` |
| `transaction_code` | Chữ | `"FT1234567890"` |
| `bank_name` | Chọn ngân hàng | `"VCB"` |
| `counterparty_account` | Số tài khoản và ngân hàng | `{"account_number": "970412345678", "bank_code": "VCB"}` |
| `direction` | Chuyển đi hay nhận về | `"outgoing"` hoặc `"incoming"` |
| `role` | Có hoặc Không | `true` hoặc `false` |

```json
{"answer": {"value": "FT1234567890"}}
```

Sau khi trả lời, tải lại `GET /review`: giao dịch có giá trị mới và `version` mới. Lỗi:

- `422 FIELD_VALUE_INVALID` với `details[0].field = "answer.value"`: giá trị sai kiểu, hiện "Giá trị chưa đúng, bạn kiểm tra lại giúp mình nhé."
- `409 INVALID_CASE_STATE`: câu đã trả lời bằng giá trị khác hoặc đã bỏ qua. Nếu `details[0].code = "TRANSACTION_NOT_FOUND"` thì giao dịch đã bị xóa; cho người dùng bỏ qua câu.

### 8.4b Form người trình báo

```http
PUT /api/v1/cases/{case_id}/reporter
Authorization: Bearer gv_case_...
```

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

- `full_name` và `phone` bắt buộc; các trường khác có thể bỏ. Ngày dạng `YYYY-MM-DD`. Số CCCD 12 số hoặc CMND 9 số.
- PUT thay toàn bộ: trường không gửi bị xóa, nên luôn gửi đủ form. Gửi lại cùng giá trị không sao.
- `200` trả giá trị đã chuẩn hóa (số điện thoại dạng `+84...`). Lấy lại giá trị đã lưu từ `GET /review`, các trường `victim.*` có `status = "confirmed"`.
- `422 FIELD_VALUE_INVALID`: mỗi dòng `details` có `field` là tên ô (`phone`, `date_of_birth`...) và `code` (`PHONE_INVALID`, `DATE_INVALID`, `DATE_IN_FUTURE`, `DATE_BEFORE_BIRTH`, `ID_NUMBER_INVALID`, `TEXT_LENGTH_INVALID`). Không có gì được lưu.
- `422 VALIDATION_ERROR`: thiếu `full_name` hoặc `phone`, hoặc có trường lạ.
- Gửi được trước hoặc sau `POST /processing`, kể cả khi vụ đã `ready`. Đơn đã tạo trước đó hiện `is_stale: true`.
- Ngày sinh, CCCD, ngày cấp, nơi cấp và địa chỉ được in vào đơn trình báo và đơn tra soát.

### 8.5 Giao dịch, confirm và kết quả

Sửa hoặc xác nhận giao dịch bằng một PATCH, luôn gửi version hiện tại:

```http
PATCH /api/v1/cases/{case_id}/transactions/{transaction_id}
If-Match: "2"
```

```json
{
  "direction": "outgoing",
  "amount_vnd": 1500000,
  "occurred_at": "2026-11-29T14:20:00+07:00",
  "confirm": true
}
```

Tiền là integer VND. Frontend không gửi totals hoặc loss. Backend tính:

```text
loss_vnd = max(total_outgoing_vnd - total_incoming_vnd, 0)
```

`POST /confirm` không có body. Thành công trả:

```ts
type ConfirmData = {
  case: {
    id: string;
    status: "ready";
    reporter_role: "victim" | "helper";
    incident_summary: string | null;
    incident_at: string | null;
    urgent_score: number;
    progress: {
      image_count: number;
      text_evidence_count: number;
      pending_field_count: number;
      pending_question_count: number;
      document_count: number;
    };
    expires_at: string;
    allowed_actions: string[];
  };
  totals: {
    total_outgoing_vnd: number;
    total_incoming_vnd: number;
    loss_vnd: number;
    currency: "VND";
  };
  action_item_count: number;
};
```

Nếu còn câu hỏi `pending`, vụ ở `needs_followup` và `POST /confirm` trả `409 INVALID_CASE_STATE`. Nếu thiếu họ tên, số điện thoại hoặc còn conflict, response là `422 CASE_NOT_CONFIRMABLE`; dùng `error.details` để đưa người dùng về đúng mục: `field = "reporter.full_name"` hoặc `"reporter.phone"` với `code = "FIELD_REQUIRED"` thì mở form người trình báo; `code = "FIELD_CONFLICT"` thì mở mục chọn giá trị. Tài khoản nhận không còn bắt buộc.

### 8.5a Việc cần làm, lời kể và kiểm tra tin nhắn

```ts
type SourceRef = {
  org: string;
  label: string;
  title: string;
  url: string;
  published: string;
};

type ActionItem = {
  id: string;
  rule_code: string;
  title: string;
  instructions: string;
  priority: number;
  due_at: string | null;
  status: "pending" | "done" | "skipped";
  completed_at: string | null;
  version: number;
  sources: SourceRef[];
};

type NarrativeResult = {
  items: ActionItem[];
  activity: string[];
  planned_by: "ai" | "rules" | null;
};

type ScamCheckResult = {
  risk_level: "low" | "medium" | "high";
  matched_patterns: string[];
  reasons: string[];
  recommended_actions: string[];
  wrong_transfer_guidance: string | null;
  disclaimer: string;
  advice: string;
  categories: string[];
  guidance: string[];
  sources: SourceRef[];
  checked_by: "ai" | "rules";
};
```

- **Việc cần làm:** nhóm theo `priority`: từ 80 "Làm ngay", 50-79 "Trong hôm nay", dưới 50 "Khi có thời gian". Đếm ngược trên đầu nhóm "Làm ngay" từ `due_at` sớm nhất. Dưới mỗi việc hiện "Nguồn: <label>" có link `url`. `GET /emergency-checklist` cũng trả `sources` cho từng việc.
- **Lời kể:** sau khi case `ready`, gửi `PUT /cases/{case_id}/narrative` với `{"content": "..."}` rồi thay danh sách việc bằng `items`. Hiện `activity` thu gọn dưới tiêu đề "AI đã làm gì". `planned_by = "rules"` nghĩa là AI chưa trả lời được và kế hoạch chỉ có các việc bắt buộc; cho người dùng gửi lại sau. Đặt timeout phía client trên 100 giây.
- **Kiểm tra tin nhắn:** hiện `advice`, `reasons`, `guidance` (4 bước khi là tin "chuyển nhầm") và `sources`. `checked_by = "rules"` nghĩa là không gọi được AI, kết quả chỉ dựa trên vài mẫu lừa đảo phổ biến; hiện câu "Chưa kiểm tra được bằng AI" và luôn hiện `disclaimer`. Ảnh chụp tin nhắn gửi `POST /scam-checks/image` (multipart, field `file`). Thường mất 5-10 giây; backend chưa có trần tổng thời gian, nên đặt timeout phía client 90 giây.
- Mọi chữ trong `advice`, `activity`, `notes`, `title`, `instructions` hiển thị dạng văn bản thường, không render HTML.

### 8.6 Tài liệu và signed URL

Các loại tài liệu:

```json
{
  "document_types": ["trace_request", "statement", "evidence_index"]
}
```

Mỗi request tối đa ba loại. `GET /documents/{document_id}/content` trả:

```ts
type DocumentAccess = {
  url: string;
  expires_at: string;
  expires_in_seconds: number;
  content_type: string;
  disclaimer: string;
};
```

URL ảnh nguồn và PDF hết hạn sau 300 giây. Không cache, log hoặc lưu lâu dài. Nếu URL hết hạn, gọi lại endpoint metadata. URL có thể là relative hoặc absolute; chuẩn hóa bằng:

```ts
const absoluteFileUrl = new URL(
  access.url,
  API_ORIGIN || window.location.origin,
).toString();
```

Dùng `fetch`/`<img>`/`<iframe>` trực tiếp với signed URL, không thêm case token và không dùng JSON helper.

## 9. Kiểu dữ liệu tối thiểu cho staff và partner

```ts
type QueueItem = {
  case_id: string;
  status: string;
  urgent_score: number;
  incident_at: string | null;
  loss_vnd: number;
  entity_count: number;
  masked_entities: string[];
  pending_risk_review: boolean;
};

type StaffCaseDetail = {
  case_id: string;
  status: string;
  urgent_score: number;
  score_version: string;
  incident_at: string | null;
  created_at: string;
  totals: {
    total_outgoing_vnd: number;
    total_incoming_vnd: number;
    loss_vnd: number;
    currency: "VND";
  };
  timeline: Array<{
    transaction_id: string;
    direction: string;
    amount_vnd: number;
    occurred_at: string;
    counterparty_entity_id: string | null;
  }>;
  entities: Array<{
    entity_id: string;
    entity_type: string;
    masked_value: string;
    roles: string[];
  }>;
  action_progress: {total: number; pending: number; done: number; skipped: number};
};

type ComponentBrief = {
  component_version: string;
  facts: {
    case_count: number;
    total_confirmed_loss_vnd: number;
    common_entity_count: number;
  };
  summary: string;
  paragraphs: string[];
  coordination_draft: string;
  requests: Array<{
    to_bank: string | null;
    paragraphs: string[];
    identifiers: Array<{
      entity_id: string;
      entity_type: "bank_account" | "phone" | "url";
      masked_value: string;
    }>;
  }>;
  drafted_by: "ai" | "template";
  requires_staff_review: true;
};

type RiskFlag = {
  flag_id: string;
  entity_id: string;
  entity_type: string | null;
  masked_value: string | null;
  risk_level: "low" | "medium" | "high";
  reason_codes: string[];
  supporting_case_count: number;
  status: "pending" | "approved" | "rejected" | "revoked";
  approved_by: string | null;
  approved_at: string | null;
  expires_at: string | null;
  review_note: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  created_at: string;
  updated_at: string;
  etag: string;
};

type Appeal = {
  appeal_id: string;
  risk_flag_id: string;
  receipt: string;
  contact_email: string;
  statement: string;
  status: "open" | "resolved" | "rejected";
  resolution_note: string | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  etag: string;
};

type AccountRiskCheck = {
  match: boolean;
  risk_level: "low" | "medium" | "high" | "unknown";
  decision: "warn" | "no_match";
  reason_codes: string[];
  message: string;
  appeal_reference: string | null;
  checked_at: string;
  disclaimer: string;
};
```

Tạo risk flag:

```json
{
  "entity_id": "d81375e2-b0d0-4a32-b279-557fee1187a0",
  "risk_level": "high",
  "reason_codes": ["MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"],
  "expires_at": null,
  "component_version": "sha256:<digest>"
}
```

Gửi appeal công khai yêu cầu statement sau làm sạch dài 20..5.000 ký tự và email hợp lệ:

```json
{
  "appeal_reference": "<signed-reference-from-risk-check>",
  "contact_email": "owner@example.test",
  "statement": "Tôi đề nghị nhân viên xem xét lại cảnh báo này."
}
```

## 10. Status và error code

| HTTP | Error code chính | Cách xử lý frontend |
|---:|---|---|
| `200` | — | đọc/cập nhật/xóa thành công |
| `201` | — | resource được tạo đồng bộ |
| `400` | `INVALID_REQUEST` | sửa header, query hoặc request; thường gặp khi thiếu `Idempotency-Key`/`If-Match` |
| `401` | `AUTHENTICATION_REQUIRED`, `INVALID_CREDENTIAL` | yêu cầu credential đúng loại; không retry mù |
| `403` | `INSUFFICIENT_SCOPE` | ẩn thao tác hoặc chuyển tài khoản staff phù hợp |
| `404` | `CASE_NOT_FOUND`, `RESOURCE_NOT_FOUND` | case có thể hết hạn/token sai; child có thể đã bị xóa |
| `405` | `METHOD_NOT_ALLOWED` | lỗi client route/method |
| `409` | `INVALID_CASE_STATE`, `INVALID_EVIDENCE_STATE`, `EVIDENCE_DUPLICATE`, `IMAGE_LIMIT_REACHED`, `STALE_RESOURCE`, `STALE_COMPONENT`, `ACTIVE_RISK_FLAG_EXISTS`, `IDEMPOTENCY_KEY_REUSED` | tải lại trạng thái hoặc bắt đầu command mới theo code |
| `413` | `FILE_TOO_LARGE`, `REQUEST_TOO_LARGE` | giảm file/body trước khi gửi lại |
| `415` | `UNSUPPORTED_MEDIA_TYPE` | chỉ dùng định dạng được hỗ trợ |
| `422` | `VALIDATION_ERROR`, `CONSENT_REQUIRED`, `FIELD_VALUE_INVALID`, `CASE_NOT_CONFIRMABLE`, `DOCUMENT_INPUT_INCOMPLETE`, `APPEAL_REFERENCE_INVALID` | hiển thị `error.details` theo field nếu có |
| `429` | `RATE_LIMITED` | chờ số giây trong `Retry-After` |
| `500` | `INTERNAL_SERVER_ERROR` | hiển thị lỗi chung và request ID |
| `503` | `MODEL_UNAVAILABLE`, `DATABASE_UNAVAILABLE`, `STORAGE_UNAVAILABLE`, `STORAGE_DELETE_FAILED`, `SERVICE_UNAVAILABLE` | cho retry có kiểm soát; giữ nguyên idempotency key nếu cùng command |

Không dùng `204`. Delete thành công luôn là `200` và `data.deleted=true`.

## 11. TypeScript fetch helper

Helper này dành cho JSON và multipart business API. Nó không dùng cho signed file URL.

```ts
const API_ORIGIN = (import.meta.env.VITE_API_ORIGIN ?? "").replace(/\/$/, "");
const API_BASE = `${API_ORIGIN}/api/v1`;

export class ApiClientError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    public readonly details: ErrorDetail[],
    public readonly requestId: string,
    public readonly retryAfter: string | null,
  ) {
    super(code);
  }
}

type ApiFetchOptions = Omit<RequestInit, "body" | "headers" | "credentials"> & {
  headers?: HeadersInit;
  json?: unknown;
  form?: FormData;
  caseToken?: string;
  staffToken?: string;
  idempotencyKey?: string;
  ifMatch?: string;
};

export async function apiFetch<T>(
  path: `/${string}`,
  options: ApiFetchOptions = {},
): Promise<{data: T; requestId: string; etag: string | null}> {
  if (options.json !== undefined && options.form !== undefined) {
    throw new Error("Chỉ được gửi json hoặc form trong một request");
  }
  if (options.caseToken && options.staffToken) {
    throw new Error("Chỉ được dùng một loại bearer token");
  }

  const headers = new Headers(options.headers);
  headers.set("X-Request-ID", `web:${crypto.randomUUID()}`);

  const bearer = options.caseToken ?? options.staffToken;
  if (bearer) headers.set("Authorization", `Bearer ${bearer}`);
  if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
  if (options.ifMatch) headers.set("If-Match", options.ifMatch);

  let body: BodyInit | undefined;
  if (options.form !== undefined) {
    body = options.form;
  } else if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }

  const {
    json: _json,
    form: _form,
    caseToken: _caseToken,
    staffToken: _staffToken,
    idempotencyKey: _idempotencyKey,
    ifMatch: _ifMatch,
    ...requestInit
  } = options;

  const response = await fetch(`${API_BASE}${path}`, {
    ...requestInit,
    headers,
    body,
    credentials: "omit",
  });

  let envelope: ApiEnvelope<T>;
  try {
    envelope = (await response.json()) as ApiEnvelope<T>;
  } catch {
    throw new ApiClientError(
      response.status,
      "INVALID_JSON_RESPONSE",
      [],
      response.headers.get("X-Request-ID") ?? "unknown",
      response.headers.get("Retry-After"),
    );
  }

  const requestId = envelope.meta.request_id;
  if (!response.ok || !envelope.success) {
    const error = envelope.success
      ? {code: "HTTP_ERROR", message: "HTTP error", details: []}
      : envelope.error;
    throw new ApiClientError(
      response.status,
      error.code,
      error.details,
      requestId,
      response.headers.get("Retry-After"),
    );
  }

  return {
    data: envelope.data,
    requestId,
    etag: response.headers.get("ETag"),
  };
}
```

Partner call phải nằm ở BFF/server-side. Server helper thêm `X-API-Key`; không chuyển key xuống browser.

## 12. Flow tạo case đề xuất

1. Gọi `GET /emergency-checklist` ngay khi vào flow; endpoint này không gọi AI hoặc database.
2. Thu consent và vai trò reporter.
3. Tạo một `Idempotency-Key`, tắt automatic retry, gọi `POST /cases`.
4. Chỉ sau `201`, lưu đồng thời `case.id`, `case.expires_at` và `access_token` trong session.
5. Upload ảnh bằng multipart `files` và/hoặc thêm text evidence.
6. Tạo key mới cho command processing, gọi `POST /cases/{id}/processing` và chờ response cuối. Không poll.
7. Gọi `GET /review` và `GET /follow-up-questions`.
8. Cho người dùng điền form người trình báo, gọi `PUT /cases/{id}/reporter`.
9. Với mỗi field/transaction, gửi `If-Match` từ `version`; khi nhận `409 STALE_RESOURCE`, tải lại review.
10. Trả lời hoặc skip mọi question pending; xử lý conflict.
11. Gọi `POST /confirm`. Nếu `422 CASE_NOT_CONFIRMABLE`, ánh xạ `error.details` về UI review.
12. Khi case `ready`, tải timeline, action items và tạo tài liệu nếu người dùng yêu cầu.
13. Với source image/PDF, lấy signed URL mới khi hết hạn. Không lưu URL vào local storage.
14. Cho phép người dùng `DELETE /cases/{id}`; backend cũng tự xóa khi hết 24 giờ.

Frontend nên dùng `allowed_actions` và status từ backend thay vì tự suy diễn state transition.

## 13. Tài liệu contract chi tiết

- [Quy ước API](api/conventions.md)
- [Casework API](api/casework-api.md)
- [Investigation API](api/investigation-api.md)
- [Risk Registry API](api/risk-registry-api.md)
- [Handoff AI](ai-integration.md)
