# Thiết kế cơ sở dữ liệu MVP — Giờ Vàng

## 1. Phạm vi

Thiết kế này ưu tiên bản demo có thể hoàn thành trong **2 ngày**. PostgreSQL là nguồn dữ liệu duy nhất.

Nguyên tắc:

- Chuẩn hóa dữ liệu cần tính chính xác hoặc cần nối giữa nhiều vụ: giao dịch và định danh.
- Dùng `JSONB` cho dữ liệu AI có schema còn thay đổi: giá trị trích xuất, câu trả lời, lý do cảnh báo.
- File ảnh và PDF nằm ở object storage/local storage; DB chỉ giữ `storage_key`.
- Mọi dữ liệu của nạn nhân thuộc một `case`; xóa `case` sẽ xóa dây chuyền các bản ghi liên quan.
- Worker quét `cases.expires_at` để tự xóa sau 24 giờ. Không cần bảng scheduler riêng cho MVP.
- Không lưu checklist khẩn cấp vì đây là nội dung tĩnh trong code.
- Không lưu lịch sử `/check` để tránh giữ thêm dữ liệu nhạy cảm không cần thiết.
- Không tạo bảng user/auth trong MVP. Tài khoản nhân viên thử và API key đối tác được cấu hình qua biến môi trường.

## 2. ERD

```mermaid
erDiagram
    CASES ||--o{ EVIDENCE : contains
    CASES ||--o{ EXTRACTED_FIELDS : has
    EVIDENCE ||--o{ EXTRACTED_FIELDS : supports
    CASES ||--o{ TRANSACTIONS : records
    EVIDENCE ||--o{ TRANSACTIONS : supports
    CASES ||--o{ FOLLOWUP_QUESTIONS : asks
    CASES ||--o{ ACTION_ITEMS : plans
    CASES ||--o{ GENERATED_DOCUMENTS : generates
    CASES ||--o{ AGENT_EVENTS : logs
    CASES ||--o{ CASE_ENTITIES : links
    ENTITIES ||--o{ CASE_ENTITIES : appears_in
    ENTITIES ||--o{ RISK_FLAGS : receives
    RISK_FLAGS ||--o{ APPEALS : challenged_by
```

## 3. Các bảng

### `cases`

Aggregate gốc của một vụ việc. Bảng chứa trạng thái pipeline, điểm khẩn cấp, thông tin nạn nhân/người hỗ trợ và thời hạn tự xóa.

Các quyết định thiết kế:

- `access_token_hash`: người dùng không đăng nhập vẫn cần secret để mở vụ; UUID trên URL không được xem là quyền truy cập.
- `victim_profile JSONB`: tránh tạo nhiều cột hồ sơ khi biểu mẫu còn thay đổi.
- `consented_at`: backend chỉ cho tải chứng cứ sau khi cột này có giá trị.
- `expires_at`: mặc định do backend đặt bằng `created_at + 24 giờ`.
- `urgent_score`: tính bằng code và lưu để hàng đợi `/console` sắp xếp nhanh.

### `evidence`

Một ảnh hoặc đoạn văn bản người dùng dán.

- `sha256` dùng phát hiện ảnh trùng trong cùng vụ.
- `storage_key` trỏ đến file, không lưu binary trong Postgres.
- `content_text` chỉ dùng cho bằng chứng dạng văn bản.
- Giới hạn tối đa 10 ảnh/vụ được kiểm tra trong service để giữ migration đơn giản.

### `extracted_fields`

Kết quả từ model vision và giá trị người dùng xác nhận.

- `raw_value` là JSON từ bộ đọc cách ly.
- `confirmed_value` chỉ có sau khi người dùng sửa/xác nhận.
- PDF, timeline và quyết định nghiệp vụ chỉ đọc `confirmed_value` với `status = 'confirmed'`.
- Không đưa toàn bộ chữ OCR thô sang agent điều phối.

### `transactions`

Dữ liệu chuẩn hóa dùng để dựng timeline và tính thiệt hại bằng code.

- Tiền dùng `BIGINT`, đơn vị đồng, không dùng `float`.
- Thiệt hại = tổng `outgoing` trừ tổng `incoming`.
- Mỗi giao dịch có thể tham chiếu một `entity` tài khoản đối ứng để gom cụm.

### `followup_questions`

Tối đa ba câu hỏi bù cho mỗi vụ. Service kiểm soát số lượng; DB giữ thứ tự, lý do và câu trả lời.

### `action_items`

Kế hoạch xử lý theo tình huống. `rule_code` giúp chạy lại luật mà không tạo trùng việc.

### `generated_documents`

Metadata của PDF. File thực nằm trong storage. `input_snapshot` lưu snapshot các trường đã xác nhận để biết PDF được tạo từ dữ liệu nào.

### `agent_events`

Nhật ký ngắn cho màn hình “Đang xử lý”. Không lưu prompt đầy đủ, ảnh, secret hoặc chain-of-thought. `payload` chỉ chứa dữ liệu an toàn để hiển thị.

### `entities` và `case_entities`

Định danh dùng để nối vụ: tài khoản ngân hàng, số điện thoại và URL.

- `fingerprint` là `HMAC-SHA256(normalized_value, server_secret)`, không phải SHA-256 thường, để hạn chế dò ngược số điện thoại/tài khoản.
- `masked_value` dùng hiển thị, ví dụ `***1234`.
- Unique `(entity_type, fingerprint)` cho phép tìm và nối nhanh.
- `case_entities` là cạnh giữa vụ và định danh; NetworkX dựng connected components trực tiếp từ dữ liệu này. Với 200 vụ không cần bảng cluster.

### `risk_flags` và `appeals`

Nhân viên phải duyệt `risk_flags.status = 'approved'` trước khi API cảnh báo công khai. API kiểm tra tài khoản chỉ đọc cờ đã duyệt và chưa hết hạn.

`appeals` hỗ trợ chủ tài khoản gửi khiếu nại. MVP không cần workflow phức tạp hơn trạng thái `open/resolved/rejected`.

## 4. Truy vấn chính

### Tính thiệt hại

```sql
SELECT
    COALESCE(SUM(amount_vnd) FILTER (WHERE direction = 'outgoing'), 0)
  - COALESCE(SUM(amount_vnd) FILTER (WHERE direction = 'incoming'), 0)
    AS loss_vnd
FROM transactions
WHERE case_id = :case_id;
```

### Hàng đợi ưu tiên

```sql
SELECT id, status, urgent_score, incident_at, created_at
FROM cases
WHERE status NOT IN ('closed', 'deleted')
ORDER BY urgent_score DESC, incident_at ASC NULLS LAST, created_at ASC;
```

### Tìm các vụ chung một định danh

```sql
SELECT ce2.case_id
FROM case_entities ce1
JOIN case_entities ce2 ON ce2.entity_id = ce1.entity_id
WHERE ce1.case_id = :case_id
  AND ce2.case_id <> ce1.case_id;
```

### API kiểm tra tài khoản

Backend chuẩn hóa số tài khoản, tính HMAC rồi chạy:

```sql
SELECT rf.risk_level, rf.reason_codes, rf.approved_at
FROM entities e
JOIN risk_flags rf ON rf.entity_id = e.id
WHERE e.entity_type = 'bank_account'
  AND e.fingerprint = :fingerprint
  AND rf.status = 'approved'
  AND (rf.expires_at IS NULL OR rf.expires_at > now())
ORDER BY rf.approved_at DESC
LIMIT 1;
```

## 5. Luồng xóa dữ liệu

1. API xác thực `access_token` bằng `cases.access_token_hash`.
2. Lấy toàn bộ `storage_key` của `evidence` và `generated_documents`.
3. Xóa file trong storage trước.
4. Trong transaction, xóa hàng `cases`; các bảng thuộc vụ bị xóa bằng `ON DELETE CASCADE`.
5. Xóa `entities` không còn liên kết và không có `risk_flags` bằng job dọn rác.
6. Ghi log vận hành không chứa PII rằng một vụ đã bị xóa. Không giữ lại `case_id` trong DB nghiệp vụ.

Worker dùng cùng luồng này cho các hàng có `expires_at <= now()`.

## 6. Mapping tính năng → bảng

| Tính năng | Bảng |
|---|---|
| F-02 tải chứng cứ | `cases`, `evidence` |
| F-03 đọc và xác nhận trường | `extracted_fields`, `agent_events` |
| F-04 hỏi bù | `followup_questions` |
| F-05 timeline và thiệt hại | `transactions` |
| F-06 PDF | `generated_documents` |
| F-07 kế hoạch | `action_items` |
| F-09 đồng ý và xóa 24h | `cases.expires_at`, cascade FK |
| F-10 hàng đợi | `cases.urgent_score` |
| F-11 đồ thị/gom cụm | `entities`, `case_entities` |
| F-13 API kiểm tra/khiếu nại | `risk_flags`, `appeals` |

## 7. Những phần cố ý chưa làm

- Không có bảng cluster: tính bằng NetworkX khi mở console.
- Không có bảng notification/job: worker quét `expires_at` định kỳ.
- Không có event sourcing hoặc vector database.
- Không có bảng riêng cho từng loại trường AI.
- Không có bảng ngân hàng/danh mục: giữ trong code vì dữ liệu nhỏ và tĩnh.
- Không có soft delete dữ liệu nạn nhân vì F-09 yêu cầu xóa hết.

Schema SQL triển khai nằm tại `alembic/schema.sql`. Khi bắt đầu dùng Alembic chính thức, chuyển nội dung này thành revision đầu tiên thay vì duy trì hai nguồn schema song song.
