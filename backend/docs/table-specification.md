# Đặc tả 12 bảng dữ liệu — Giờ Vàng

Tài liệu này mô tả schema PostgreSQL trong `alembic/schema.sql`.

## Quy ước chung

| Quy ước | Ý nghĩa |
|---|---|
| `UUID` | Khóa định danh không tuần tự, sinh bằng `gen_random_uuid()` |
| `TIMESTAMPTZ` | Thời gian có múi giờ; backend ghi và trao đổi theo UTC |
| `JSONB` | Dữ liệu có cấu trúc nhưng còn thay đổi trong thời gian làm MVP |
| `BYTEA` | Dữ liệu nhị phân như hash hoặc HMAC |
| `NOT NULL` | Bắt buộc có giá trị |
| `NULL` | Có thể chưa có hoặc không áp dụng |
| `ON DELETE CASCADE` | Xóa bản ghi cha sẽ xóa bản ghi con |
| `ON DELETE SET NULL` | Xóa bản ghi được tham chiếu không làm mất bản ghi hiện tại |

Không lưu ảnh và PDF trực tiếp trong PostgreSQL. File nằm trong local/object storage, còn DB giữ `storage_key`.

---

## 1. `cases` — Vụ việc

### Mục đích

Là bảng gốc của toàn bộ quy trình xử lý một vụ lừa đảo. Bảng giữ trạng thái pipeline, thông tin người báo cáo, điểm khẩn cấp, sự đồng ý và thời hạn tự xóa.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID nội bộ của vụ việc; xuất hiện trên URL `/case/:id` nhưng không được xem là secret truy cập. |
| `access_token_hash` | `BYTEA` | Có | Không có mặc định | Hash của access token dùng để truy cập vụ khi người dùng không đăng nhập. Backend chỉ trả token gốc một lần khi tạo vụ. |
| `status` | `TEXT` | Có | `created` | Trạng thái xử lý. Chỉ nhận `created`, `processing`, `needs_review`, `needs_followup`, `confirmed`, `ready`, `closed`. |
| `reporter_role` | `TEXT` | Có | `victim` | Vai trò người khai báo. Chỉ nhận `victim` hoặc `helper`. |
| `victim_profile` | `JSONB` | Có | `{}` | Hồ sơ nạn nhân, ví dụ họ tên, số điện thoại, giấy tờ và địa chỉ. Chỉ chứa những trường cần để soạn hồ sơ. |
| `helper_info` | `JSONB` | Không | `NULL` | Thông tin người thân hỗ trợ, ví dụ họ tên, quan hệ và số điện thoại. Chỉ được có giá trị khi `reporter_role = 'helper'`. |
| `incident_summary` | `TEXT` | Không | `NULL` | Mô tả ngắn về vụ việc đã được người dùng xác nhận hoặc hệ thống tổng hợp từ dữ liệu xác nhận. |
| `incident_at` | `TIMESTAMPTZ` | Không | `NULL` | Thời điểm vụ việc bắt đầu hoặc thời điểm giao dịch đầu tiên. Dùng tính độ khẩn và sắp hàng đợi. |
| `urgent_score` | `SMALLINT` | Có | `0`, từ `0` đến `100` | Điểm khẩn cấp do code tính. Điểm cao được xử lý trước trên bàn điều tra. |
| `consent_version` | `TEXT` | Có | Không có mặc định | Phiên bản nội dung đồng ý mà người dùng đã chấp thuận, ví dụ `2026-11-30`. |
| `consented_at` | `TIMESTAMPTZ` | Có | Không có mặc định | Thời điểm người dùng đồng ý cho hệ thống xử lý dữ liệu và chứng cứ. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo vụ. |
| `updated_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm cập nhật vụ gần nhất. Service phải cập nhật trường này khi thay đổi dữ liệu. |
| `expires_at` | `TIMESTAMPTZ` | Có | Backend thiết lập | Thời điểm worker phải tự xóa vụ, thông thường bằng thời điểm tạo cộng 24 giờ. Phải lớn hơn `created_at`. |

### Chỉ mục

- `ix_cases_triage`: sắp xếp hàng đợi theo `urgent_score`, `incident_at`, `created_at`; bỏ qua vụ đã đóng.
- `ix_cases_expiry`: giúp worker tìm nhanh các vụ hết hạn.

### Quan hệ

`cases` có quan hệ một-nhiều với `evidence`, `extracted_fields`, `transactions`, `followup_questions`, `action_items`, `generated_documents`, `agent_events` và `case_entities`.

---

## 2. `evidence` — Chứng cứ

### Mục đích

Lưu metadata của ảnh và nội dung văn bản người dùng cung cấp. File ảnh nằm ngoài DB.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID chứng cứ. |
| `case_id` | `UUID` | Có | FK → `cases.id`, cascade | Vụ việc sở hữu chứng cứ. |
| `evidence_type` | `TEXT` | Có | `image` hoặc `text` | Phân biệt ảnh tải lên và nội dung người dùng dán. |
| `original_filename` | `TEXT` | Không | `NULL` | Tên file ban đầu để hiển thị. Không dùng trực tiếp làm đường dẫn lưu trữ. |
| `mime_type` | `TEXT` | Có | Service chỉ chấp nhận loại cho phép | MIME type đã được backend kiểm tra, ví dụ `image/png`, `image/jpeg`, `text/plain`. |
| `size_bytes` | `INTEGER` | Có | Từ `0` đến `5.242.880` | Kích thước file hoặc nội dung theo byte. Mỗi ảnh không vượt quá 5 MB. |
| `sha256` | `BYTEA` | Có | Unique cùng `case_id` | SHA-256 của nội dung dùng phát hiện chứng cứ trùng trong cùng vụ. |
| `storage_key` | `TEXT` | Không | Bắt buộc với `image` | Khóa file trong local/object storage. Không chứa URL public lâu dài. |
| `content_text` | `TEXT` | Không | Bắt buộc với `text` | Nội dung người dùng dán. Không áp dụng cho ảnh. |
| `processing_status` | `TEXT` | Có | `pending` | Trạng thái xử lý: `pending`, `processing`, `processed`, `failed`. |
| `error_code` | `TEXT` | Không | `NULL` | Mã lỗi máy đọc được khi xử lý thất bại, ví dụ `VISION_TIMEOUT`; không lưu stack trace hoặc secret. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm nhận chứng cứ. |

### Luật nghiệp vụ

- Nếu `evidence_type = 'image'`: `storage_key` phải có và `content_text` phải rỗng.
- Nếu `evidence_type = 'text'`: `content_text` phải có và `storage_key` phải rỗng.
- Cặp `(case_id, sha256)` là duy nhất.
- Giới hạn tối đa 10 ảnh trên mỗi vụ được kiểm tra tại service để tránh trigger phức tạp.

---

## 3. `extracted_fields` — Trường do AI trích xuất

### Mục đích

Lưu giá trị model vision đọc từ chứng cứ, độ tin cậy và giá trị cuối cùng do người dùng xác nhận.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID của một trường trích xuất. |
| `case_id` | `UUID` | Có | FK → `cases.id`, cascade | Vụ việc chứa trường này. |
| `evidence_id` | `UUID` | Không | FK → `evidence.id`, cascade | Chứng cứ nguồn. Có thể rỗng nếu giá trị được nhập trực tiếp qua câu hỏi bù. |
| `field_key` | `TEXT` | Có | Không có mặc định | Tên ổn định cho code, ví dụ `victim.full_name`, `transaction.code`, `recipient.account_number`. |
| `raw_value` | `JSONB` | Có | Không có mặc định | Giá trị JSON do bộ đọc cách ly trả về. Không được dùng trực tiếp để tạo hồ sơ chính thức. |
| `confidence` | `NUMERIC(4,3)` | Không | Từ `0` đến `1` | Độ tin cậy của model, ví dụ `0.925`. Rỗng với giá trị không do model sinh ra. |
| `status` | `TEXT` | Có | `extracted` | Trạng thái: `extracted`, `confirmed`, `rejected`, `conflict`. |
| `confirmed_value` | `JSONB` | Không | Bắt buộc khi đã xác nhận | Giá trị sau khi người dùng kiểm tra và sửa. Timeline, PDF và luật nghiệp vụ chỉ dùng trường này. |
| `confirmed_at` | `TIMESTAMPTZ` | Không | Bắt buộc khi đã xác nhận | Thời điểm người dùng xác nhận giá trị. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo kết quả trích xuất. |
| `updated_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm cập nhật gần nhất. |

### Luật nghiệp vụ

Khi `status = 'confirmed'`, cả `confirmed_value` và `confirmed_at` phải có giá trị. Agent điều phối không nhận chữ OCR thô; agent chỉ nhận dữ liệu đã qua schema và sanitizer.

---

## 4. `entities` — Định danh liên kết

### Mục đích

Lưu dạng đã chuẩn hóa và bảo vệ của tài khoản ngân hàng, số điện thoại hoặc URL. Các định danh này dùng để nối nhiều vụ và kiểm tra rủi ro.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID định danh. |
| `entity_type` | `TEXT` | Có | `bank_account`, `phone`, `url` | Loại định danh. |
| `fingerprint` | `BYTEA` | Có | Unique cùng `entity_type` | `HMAC-SHA256` của giá trị đã chuẩn hóa với secret phía server. Dùng so khớp mà không cần lưu giá trị rõ. |
| `masked_value` | `TEXT` | Có | Không có mặc định | Giá trị đã che để nhân viên nhận biết, ví dụ `VCB •••• 1234`. |
| `metadata` | `JSONB` | Có | `{}` | Thuộc tính không nhạy cảm, ví dụ mã ngân hàng hoặc hostname của URL. Không lưu số tài khoản đầy đủ. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm định danh xuất hiện lần đầu. |

### Luật nghiệp vụ

Cặp `(entity_type, fingerprint)` là duy nhất. Backend phải dùng cùng một quy tắc chuẩn hóa trước khi tính HMAC, ví dụ bỏ khoảng trắng trong số tài khoản và chuyển hostname về chữ thường.

---

## 5. `transactions` — Giao dịch

### Mục đích

Lưu giao dịch đã chuẩn hóa để dựng timeline và tính thiệt hại bằng code.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID giao dịch. |
| `case_id` | `UUID` | Có | FK → `cases.id`, cascade | Vụ việc chứa giao dịch. |
| `evidence_id` | `UUID` | Không | FK → `evidence.id`, set null | Chứng cứ hỗ trợ giao dịch. Nếu chứng cứ bị xóa riêng, giao dịch vẫn còn cho đến khi vụ bị xóa. |
| `counterparty_entity_id` | `UUID` | Không | FK → `entities.id`, set null | Định danh tài khoản đối ứng dùng để gom cụm. |
| `direction` | `TEXT` | Có | `outgoing` hoặc `incoming` | Tiền đi khỏi nạn nhân hay tiền nạn nhân nhận lại. |
| `amount_vnd` | `BIGINT` | Có | Lớn hơn `0` | Số tiền nguyên theo đơn vị đồng. Không dùng `float` hoặc đơn vị triệu đồng. |
| `occurred_at` | `TIMESTAMPTZ` | Có | Không có mặc định | Thời điểm giao dịch xảy ra. |
| `transaction_code` | `TEXT` | Không | `NULL` | Mã giao dịch do ngân hàng hoặc ví cung cấp. |
| `bank_name` | `TEXT` | Không | `NULL` | Tên hoặc mã ngân hàng liên quan. |
| `counterparty_name` | `TEXT` | Không | `NULL` | Tên hiển thị của bên đối ứng như xuất hiện trên chứng cứ. Đây chưa phải kết luận danh tính. |
| `is_confirmed` | `BOOLEAN` | Có | `false` | Cho biết giao dịch đã được người dùng xác nhận hay chưa. Chỉ giao dịch xác nhận mới được đưa vào PDF và phép tính chính thức. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo bản ghi. |
| `updated_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm cập nhật gần nhất. |

### Công thức thiệt hại

`thiệt hại = tổng outgoing đã xác nhận - tổng incoming đã xác nhận`.

Với ca chị Lan: `200.000 + 1.500.000 + 5.000.000 - 260.000 = 6.440.000đ`.

---

## 6. `followup_questions` — Câu hỏi bổ sung

### Mục đích

Lưu tối đa ba câu hỏi mà hệ thống đặt ra khi thông tin còn thiếu, mâu thuẫn hoặc chứng cứ bị cắt.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID câu hỏi. |
| `case_id` | `UUID` | Có | FK → `cases.id`, cascade | Vụ việc được hỏi. |
| `sequence_no` | `SMALLINT` | Có | Từ `1` đến `3` | Thứ tự hiển thị câu hỏi. Mỗi số chỉ xuất hiện một lần trong một vụ. |
| `question` | `TEXT` | Có | Không có mặc định | Nội dung câu hỏi bằng tiếng Việt, ngắn và chỉ hỏi một vấn đề. |
| `reason` | `TEXT` | Có | Không có mặc định | Giải thích vì sao cần thông tin này, ví dụ “Mã giao dịch bị cắt trong ảnh”. |
| `answer` | `JSONB` | Không | `NULL` | Câu trả lời có cấu trúc; có thể là văn bản, thời gian hoặc tham chiếu chứng cứ mới. |
| `status` | `TEXT` | Có | `pending` | Trạng thái: `pending`, `answered`, `skipped`. |
| `answered_at` | `TIMESTAMPTZ` | Không | `NULL` | Thời điểm người dùng trả lời hoặc bỏ qua. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo câu hỏi. |

### Luật nghiệp vụ

Cặp `(case_id, sequence_no)` là duy nhất. DB giới hạn `sequence_no` từ 1 đến 3; service không được tạo quá ba câu hỏi cho một vụ.

---

## 7. `action_items` — Việc cần làm

### Mục đích

Lưu kế hoạch xử lý được sinh bằng luật theo từng tình huống, ví dụ gọi ngân hàng, khóa thẻ hoặc lưu giữ tin nhắn.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID công việc. |
| `case_id` | `UUID` | Có | FK → `cases.id`, cascade | Vụ việc sở hữu công việc. |
| `rule_code` | `TEXT` | Có | Unique cùng `case_id` | Mã luật tạo việc, ví dụ `CALL_BANK_NOW`; dùng upsert khi kế hoạch được tính lại. |
| `title` | `TEXT` | Có | Không có mặc định | Tiêu đề ngắn hiển thị cho người dùng. |
| `instructions` | `TEXT` | Có | Không có mặc định | Các bước thực hiện cụ thể. Không tuyên bố đảm bảo lấy lại được tiền. |
| `priority` | `SMALLINT` | Có | `0` | Độ ưu tiên hiển thị. Giá trị lớn được đặt trước. |
| `due_at` | `TIMESTAMPTZ` | Không | `NULL` | Hạn đề xuất. Rỗng nếu công việc không có thời hạn rõ ràng. |
| `status` | `TEXT` | Có | `pending` | Trạng thái: `pending`, `done`, `skipped`. |
| `completed_at` | `TIMESTAMPTZ` | Không | `NULL` | Thời điểm hoàn thành hoặc bỏ qua. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo công việc. |
| `updated_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm cập nhật gần nhất. |

### Luật nghiệp vụ

Cặp `(case_id, rule_code)` là duy nhất. Khi có chứng cứ mới, service chạy lại luật và upsert theo `rule_code`, không tạo công việc trùng.

---

## 8. `generated_documents` — Tài liệu PDF

### Mục đích

Lưu metadata và vị trí file của đơn tra soát, bản tường trình và danh mục chứng cứ đã sinh.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID tài liệu. |
| `case_id` | `UUID` | Có | FK → `cases.id`, cascade | Vụ việc sở hữu tài liệu. |
| `document_type` | `TEXT` | Có | Ba giá trị cho phép | `trace_request`: đơn tra soát; `statement`: bản tường trình; `evidence_index`: danh mục chứng cứ. |
| `bank_name` | `TEXT` | Không | `NULL` | Ngân hàng nhận đơn tra soát. Bắt buộc ở tầng service đối với `trace_request`; không áp dụng cho hai loại còn lại. |
| `storage_key` | `TEXT` | Có | Không có mặc định | Khóa file PDF trong storage. Backend tạo signed URL ngắn hạn khi tải. |
| `input_snapshot` | `JSONB` | Có | Không có mặc định | Snapshot dữ liệu đã xác nhận dùng để tạo PDF. Giúp kiểm tra tài liệu có lỗi thời sau khi người dùng sửa dữ liệu hay không. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo tài liệu. |

### Luật nghiệp vụ

Chỉ dữ liệu đã xác nhận được đưa vào `input_snapshot`. Nếu dữ liệu thay đổi, service sinh tài liệu mới thay vì ghi đè file cũ; khi xóa vụ phải xóa mọi phiên bản trong storage.

---

## 9. `agent_events` — Nhật ký xử lý của agent

### Mục đích

Cung cấp tiến trình ngắn, an toàn cho màn hình “Đang xử lý” và hỗ trợ tìm lỗi vận hành.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `BIGINT IDENTITY` | Có | PK, tự tăng | Số thứ tự sự kiện, dùng phát sự kiện mới theo đúng thứ tự. |
| `case_id` | `UUID` | Có | FK → `cases.id`, cascade | Vụ việc phát sinh sự kiện. |
| `event_type` | `TEXT` | Có | Không có mặc định | Mã sự kiện, ví dụ `evidence_uploaded`, `vision_completed`, `followup_required`, `pdf_generated`. |
| `step_status` | `TEXT` | Có | Bốn giá trị cho phép | Trạng thái bước: `started`, `completed`, `failed`, `info`. |
| `display_message` | `TEXT` | Có | Không có mặc định | Câu tiếng Việt an toàn để hiển thị, ví dụ “Đã đọc 4/6 ảnh”. |
| `payload` | `JSONB` | Có | `{}` | Metadata nhỏ phục vụ UI, ví dụ số ảnh đã xử lý. Không chứa prompt đầy đủ, chain-of-thought, secret hoặc chữ OCR thô. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm sự kiện xảy ra. |

### Luật nghiệp vụ

UI truy vấn theo `(case_id, id)` để lấy các sự kiện mới. `agent_events` không phải audit log pháp lý và sẽ bị xóa cùng vụ.

---

## 10. `case_entities` — Liên kết vụ việc với định danh

### Mục đích

Là bảng nối nhiều-nhiều giữa `cases` và `entities`. NetworkX dùng các liên kết này để dựng đồ thị và tìm cụm vụ liên quan.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `case_id` | `UUID` | Có | PK thành phần, FK → `cases.id`, cascade | Vụ việc chứa định danh. |
| `entity_id` | `UUID` | Có | PK thành phần, FK → `entities.id`, cascade | Định danh xuất hiện trong vụ. |
| `role` | `TEXT` | Có | Bốn giá trị cho phép | Vai trò: `recipient`, `sender`, `contact`, `mentioned`. |
| `source_type` | `TEXT` | Có | Ba giá trị cho phép | Nguồn tạo liên kết: `transaction`, `evidence`, `confirmed_field`. |
| `first_seen_at` | `TIMESTAMPTZ` | Không | `NULL` | Thời điểm định danh xuất hiện trong diễn biến vụ nếu xác định được. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo liên kết. |

### Khóa chính

Khóa chính tổng hợp `(case_id, entity_id, role)` cho phép một định danh có nhiều vai trò khác nhau trong cùng vụ nhưng không lặp lại cùng vai trò.

### Luật nghiệp vụ

Một cụm là connected component của đồ thị hai phía `case ↔ entity`. MVP tính cụm khi mở bàn điều tra; không lưu bảng `clusters`.

---

## 11. `risk_flags` — Cờ cảnh báo rủi ro

### Mục đích

Lưu đánh giá rủi ro đối với một định danh. Cờ chỉ được trả cho API công khai sau khi nhân viên duyệt.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID cờ rủi ro. |
| `entity_id` | `UUID` | Có | FK → `entities.id`, cascade | Tài khoản, số điện thoại hoặc URL được đánh giá. |
| `risk_level` | `TEXT` | Có | `low`, `medium`, `high` | Mức rủi ro. Đây là cảnh báo dựa trên báo cáo, không phải kết luận một người phạm tội. |
| `reason_codes` | `JSONB` | Có | `[]` | Danh sách mã lý do do code tạo, ví dụ `MULTIPLE_REPORTS`, `SHARED_ACCOUNT`, `RECENT_HIGH_LOSS`. |
| `supporting_case_count` | `INTEGER` | Có | `0`, không âm | Số vụ còn tồn tại hỗ trợ cờ này. Giá trị phải được tính từ dữ liệu, không để model tự viết. |
| `status` | `TEXT` | Có | `pending` | Trạng thái duyệt: `pending`, `approved`, `rejected`, `revoked`. |
| `approved_by` | `TEXT` | Không | Bắt buộc khi approved | Định danh nhân viên thử đã duyệt, không cần FK user trong MVP. |
| `approved_at` | `TIMESTAMPTZ` | Không | Bắt buộc khi approved | Thời điểm duyệt công khai. |
| `expires_at` | `TIMESTAMPTZ` | Không | `NULL` | Thời điểm cờ hết hiệu lực. `NULL` nghĩa là chưa đặt hạn; vẫn có thể bị thu hồi. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm tạo đề xuất cảnh báo. |
| `updated_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm cập nhật gần nhất. |

### Luật nghiệp vụ

- Khi `status = 'approved'`, `approved_by` và `approved_at` bắt buộc có giá trị.
- API chỉ đọc cờ `approved` và chưa hết hạn.
- Sau khi một vụ bị xóa, service phải tính lại `supporting_case_count`; nếu không còn vụ hỗ trợ thì chuyển cờ sang `revoked`.
- Nội dung trả ra ngoài phải dùng cách diễn đạt “có báo cáo rủi ro”, không kết luận chủ tài khoản là kẻ lừa đảo.

---

## 12. `appeals` — Khiếu nại cảnh báo

### Mục đích

Cho phép chủ tài khoản hoặc bên liên quan yêu cầu xem xét một cờ cảnh báo có thể bị gắn nhầm.

### Các trường

| Trường | Kiểu | Bắt buộc | Mặc định/ràng buộc | Mô tả |
|---|---|---:|---|---|
| `id` | `UUID` | Có | PK, `gen_random_uuid()` | ID khiếu nại. |
| `risk_flag_id` | `UUID` | Có | FK → `risk_flags.id`, cascade | Cờ rủi ro bị khiếu nại. |
| `contact_email` | `TEXT` | Có | Không có mặc định | Email để phản hồi. Service phải chuẩn hóa, kiểm tra định dạng và không trả trường này qua API công khai. |
| `statement` | `TEXT` | Có | Không có mặc định | Nội dung giải trình của người khiếu nại. Phải giới hạn độ dài ở API. |
| `status` | `TEXT` | Có | `open` | Trạng thái: `open`, `resolved`, `rejected`. |
| `resolution_note` | `TEXT` | Không | `NULL` | Ghi chú kết quả xử lý dành cho nhân viên. Không chứa secret hoặc thông tin không cần thiết. |
| `created_at` | `TIMESTAMPTZ` | Có | `now()` | Thời điểm gửi khiếu nại. |
| `resolved_at` | `TIMESTAMPTZ` | Không | `NULL` | Thời điểm hoàn tất xử lý. |

### Luật nghiệp vụ

Khi chấp nhận khiếu nại, service cập nhật `appeals.status = 'resolved'` và chuyển `risk_flags.status` sang `revoked` hoặc mức phù hợp. Khi từ chối, dùng `appeals.status = 'rejected'` và giữ trạng thái cờ theo quyết định của nhân viên.

---

## Ma trận xóa dữ liệu

| Bản ghi bị xóa | Kết quả |
|---|---|
| `cases` | Cascade đến chứng cứ, trường trích xuất, giao dịch, câu hỏi, công việc, PDF, agent event và liên kết định danh. File storage phải được service xóa trước transaction DB. |
| `evidence` | Cascade trường trích xuất lấy từ chứng cứ; `transactions.evidence_id` chuyển thành `NULL`. |
| `entities` | Cascade liên kết `case_entities` và các `risk_flags`. Chỉ xóa entity khi không còn vụ hoặc cờ cần giữ. |
| `risk_flags` | Cascade các `appeals` của cờ đó. |

## Thứ tự triển khai trong 2 ngày

### Bắt buộc để chạy luồng nạn nhân

1. `cases`
2. `evidence`
3. `extracted_fields`
4. `transactions`
5. `followup_questions`
6. `action_items`
7. `generated_documents`
8. `agent_events`

### Làm sau để hoàn thiện vòng cảnh báo

9. `entities`
10. `case_entities`
11. `risk_flags`
12. `appeals`

Nếu thiếu thời gian, chỉ triển khai CRUD đầy đủ cho tám bảng đầu. Bốn bảng cuối có thể seed dữ liệu demo và cung cấp API đọc trước, sau đó mới bổ sung workflow duyệt và khiếu nại.
