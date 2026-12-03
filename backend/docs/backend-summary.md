# Tổng hợp backend Giờ Vàng (cho A và C)

Cập nhật ngày 03/12/2026 theo nhánh `feat/hackathon-runnable-backend`. File này ghi mọi thứ backend đang làm, gồm cả phần nối thư viện agent trong `agent/` (commit `0d0dc85`). Hình dạng request và response của từng endpoint nằm ở [frontend-integration.md](frontend-integration.md) và [api/README.md](api/README.md).

C nên đọc mục 1 đến 5 và mục 10. A nên đọc mục 1, 5, 8, 11 và 12. Mục 13 cho cả hai.

## 1. Tổng quan

- FastAPI, Python 3.12, một database PostgreSQL (Supabase), file lưu trên ổ đĩa của server. Chạy hai tiến trình: API và worker.
- Bốn phần nghiệp vụ, cộng một cổng MCP:

| Phần | Yêu cầu | Làm gì |
|---|---|---|
| `safety` | F-01, F-08 | Checklist khẩn cấp; kiểm tra tin nhắn và ảnh chụp tin nhắn |
| `casework` | F-02 đến F-07, F-09, F-14 | Vụ việc của người bị lừa: đồng ý, chứng cứ, đọc ảnh, xem lại, xác nhận, dòng thời gian, việc cần làm, lời kể, hồ sơ PDF, xóa |
| `investigation` | F-10 đến F-12 | Bàn điều tra cho nhân viên: hàng đợi, đồ thị nối các vụ, tóm tắt, duyệt cảnh báo và khiếu nại |
| `risk_registry` | F-13, US-16 | Kiểm tra tài khoản nhận cho đối tác (ví mô phỏng), khiếu nại công khai |
| MCP | F-15 | Hai công cụ kiểm tra cho trợ lý AI, chạy qua stdio |

- Mỗi request chạy xong mới trả. Không có hàng đợi, event, SSE hay WebSocket; frontend chỉ chờ response.
- Mọi response JSON, cả thành công lẫn lỗi, có khuôn `{success, data, error, meta: {request_id}}`. Header `X-Request-ID` bằng `meta.request_id`. Lỗi có `code` cố định (ví dụ `CASE_NOT_FOUND`), `message` tiếng Việt và `details`. Xóa thành công trả `200` với `data.deleted = true`.
- Không có trang `/docs` hay OpenAPI. Hợp đồng API là các file trong `backend/docs/api/`.
- Tiền là số nguyên đồng. Giờ trả theo UTC, luôn có múi giờ.

## 2. Luồng của người bị lừa

| Bước | Endpoint | Backend làm |
|---|---|---|
| Màn đầu | `GET /emergency-checklist` | 4 việc bắt buộc, mỗi việc có nguồn. `?scenario=wrong_transfer` trả 4 bước cho người nhận tiền "chuyển nhầm". Không gọi AI, không đọc DB |
| Kiểm tra tin nhắn | `POST /scam-checks/message`, `POST /scam-checks/image` | AI phân loại; kết quả không thấp hơn 4 luật sàn; lời khuyên có nguồn. Không lưu gì |
| Tạo vụ | `POST /cases` | Bắt buộc `consent.accepted = true`. Vai trò `victim`, hoặc `helper` (người nhà làm hộ, kèm tên và quan hệ). Trả case token đúng một lần. Vụ tự xóa sau 24 giờ |
| Gửi chứng cứ | `POST /cases/{id}/evidence/images`, `POST /cases/{id}/evidence/text` | Tối đa 10 ảnh mỗi vụ; PNG hoặc JPEG, tối đa 5 MiB và 40 MP; kiểm magic bytes. Ảnh trùng (cùng SHA-256) trả trong `duplicates`. Văn bản dán tối đa 100 KiB |
| Đọc chứng cứ | `POST /cases/{id}/processing` | AI đọc mọi ảnh và văn bản dán mới trong một lần gọi, chứng cứ đã đọc gửi kèm làm bối cảnh. Văn bản dán vẫn được lọc số điện thoại và link bằng code. Tạo trường và giao dịch chưa xác nhận, ghi chú bill giả. Sau đó agent chọn câu hỏi bổ sung về giao dịch, tối đa 3 câu mỗi vụ |
| Xem lại | `GET /cases/{id}/review`, `PATCH /cases/{id}/fields/{field_id}`, `PATCH /cases/{id}/transactions/{transaction_id}`, `/cases/{id}/follow-up-questions/*`, `PUT /cases/{id}/reporter` | Người dùng xác nhận, sửa hoặc bỏ từng trường; sửa và xác nhận từng giao dịch; trả lời hoặc bỏ qua câu hỏi (câu trả lời ghi vào giao dịch); điền form người trình báo |
| Xác nhận | `POST /cases/{id}/confirm` | Chặn nếu còn câu hỏi chưa xử lý, còn xung đột hoặc thiếu trường bắt buộc. Tính tổng tiền, nối định danh vào đồ thị, tính điểm khẩn, lập việc cần làm. Vụ thành `ready` |
| Sau xác nhận | `GET /cases/{id}/timeline`, `/cases/{id}/action-items/*`, `PUT /cases/{id}/narrative`, `/cases/{id}/documents/*` | Dòng thời gian và thiệt hại; việc cần làm có nguồn và hạn; lời kể để AI chọn thêm việc; 3 loại PDF |
| Xóa | `DELETE /cases/{id}` | Xóa dữ liệu trong DB và file. Tự xóa sau 24 giờ dùng cùng chức năng |

Quy tắc:

- Chỉ giao dịch người dùng đã xác nhận được tính vào thiệt hại, dòng thời gian, hồ sơ, đồ thị và cảnh báo. Thiệt hại bằng tổng chuyển đi trừ tổng nhận về, không âm.
- Hai trường cần có trước khi xác nhận: họ tên và số điện thoại người trình báo, nhập bằng `PUT /cases/{id}/reporter`. Thiếu thì `POST /confirm` trả `422 CASE_NOT_CONFIRMABLE` với `details` trỏ tới `reporter.full_name`, `reporter.phone`. Tài khoản nhận không còn bắt buộc. Câu hỏi đã bỏ qua không chặn xác nhận.
- Câu hỏi bổ sung chỉ hỏi về giao dịch (mã giao dịch, ngân hàng, tài khoản nhận, số tiền, giờ, chiều tiền, có thuộc vụ không). Code liệt kê chỗ thiếu, agent chọn hỏi gì và viết lời. AI lỗi thì dùng câu mẫu của code. Tối đa 3 câu cho cả vòng đời vụ, đếm trong DB.
- Trường chỉ nhận một giá trị (họ tên, số điện thoại, địa chỉ, lời kể, giờ bắt đầu) mà có nhiều giá trị khác nhau thì thành xung đột; người dùng chọn một.
- Trạng thái vụ: `created`, `processing`, `needs_followup` hoặc `needs_review`, rồi `ready`. Khi vụ đã `ready`, tải thêm hay xóa chứng cứ, sửa trường hay giao dịch thì vụ về `processing` và phải xác nhận lại; gửi lời kể thì không. `GET /cases/{id}` trả `allowed_actions` theo trạng thái. Có trạng thái `closed` nhưng chưa có endpoint đóng vụ.
- Case token là thứ duy nhất mở được vụ. UUID trong URL không phải mật khẩu; token sai hoặc tài nguyên của vụ khác đều trả `404`.

## 3. Danh sách endpoint

Base path `/api/v1`, trừ `/` và `/health/*`.

Quyền: **P** công khai; **C** case token (`Authorization: Bearer gv_case_...`); **S** token nhân viên (`Authorization: Bearer ...`) kèm scope; **K** khóa đối tác (`X-API-Key`). Ghi chú: **IK** cần `Idempotency-Key`; **IM** cần `If-Match`; **RL** có giới hạn tần suất.

| Endpoint | Quyền | Ghi chú |
|---|---|---|
| `GET /`, `GET /health/live`, `GET /health/ready` | P | `ready` kiểm kết nối DB |
| `GET /emergency-checklist` | P | RL |
| `POST /scam-checks/message`, `POST /scam-checks/image` | P | RL |
| `POST /cases` | P | IK, RL |
| `GET /cases/{id}`, `DELETE /cases/{id}` | C | |
| `POST /cases/{id}/evidence/images`, `POST /cases/{id}/evidence/text`, `GET /cases/{id}/evidence` | C | |
| `GET /cases/{id}/evidence/{evidence_id}/content`, `DELETE /cases/{id}/evidence/{evidence_id}`, `POST /cases/{id}/evidence/{evidence_id}/retry` | C | |
| `POST /cases/{id}/processing` | C | IK |
| `GET /cases/{id}/review`, `PATCH /cases/{id}/fields/{field_id}` | C | PATCH cần IM |
| `GET /cases/{id}/follow-up-questions`, `PUT /cases/{id}/follow-up-questions/{question_id}/answer`, `PUT /cases/{id}/follow-up-questions/{question_id}/skip` | C | |
| `PUT /cases/{id}/reporter` | C | |
| `POST /cases/{id}/confirm` | C | |
| `GET /cases/{id}/timeline`, `PATCH /cases/{id}/transactions/{transaction_id}` | C | PATCH cần IM |
| `GET /cases/{id}/action-items`, `PATCH /cases/{id}/action-items/{item_id}` | C | PATCH cần IM |
| `PUT /cases/{id}/narrative` | C | RL |
| `POST /cases/{id}/documents`, `GET /cases/{id}/documents`, `GET /cases/{id}/documents/{document_id}/content` | C | POST cần IK |
| `GET /files/{token}` | Link có chữ ký | Mở ảnh nguồn và PDF, hạn 300 giây |
| `GET /console/cases`, `GET /console/cases/{id}`, `GET /console/cases/{id}/component`, `POST /console/cases/{id}/component/brief` | S `console:read` | |
| `GET /console/risk-flags`, `POST /console/risk-flags` | S `risk:review` | POST cần IK |
| `POST /console/risk-flags/{flag_id}/approve`, `/reject`, `/revoke` | S `risk:review` | IM |
| `GET /console/appeals`, `POST /console/appeals/{appeal_id}/resolve`, `/reject` | S `appeal:review` | POST cần IM |
| `POST /risk-checks/accounts` | K `risk:check` | RL theo khóa |
| `POST /appeals` | P | IK, RL theo IP và theo `appeal_reference` |

MCP (stdio): `check_recipient_account`, `check_message_scam`.

## 4. Bàn điều tra, cảnh báo và khiếu nại

- **Hàng đợi** (`GET /console/cases`): sắp theo điểm khẩn giảm dần, rồi giờ xảy ra, giờ tạo, id. Lọc theo trạng thái và điểm tối thiểu, phân trang bằng cursor.
- **Điểm khẩn** (bản `hackathon-v1`, 0 đến 100): code tính lúc xác nhận vụ. Thời gian từ lúc xảy ra tới lúc chấm được tối đa 40 điểm, thiệt hại tối đa 30, số lần chuyển đi tối đa 15, có tài khoản nhận 10, có liên hệ của kẻ lừa 5.
- **Chi tiết vụ** (`GET /console/cases/{id}`): tổng tiền, dòng thời gian đã xác nhận, định danh đã che (ví dụ `VCB •••• 5678`), tiến độ việc cần làm. Không trả tên, số điện thoại của nạn nhân, ảnh, lời kể hay token.
- **Đồ thị** (`/console/cases/{id}/component`): nối các vụ qua định danh chung (tài khoản nhận, số điện thoại, link), chỉ từ dữ liệu đã xác nhận. Dựng lại mỗi lần gọi; `component_version` là mã băm để biết đồ thị đã đổi.
- **Tóm tắt** (`/console/cases/{id}/component/brief`): con số trong `facts` do code tính. Backend đưa component (thiệt hại và giao dịch đã xác nhận, định danh đã che) cho `cluster.summarize_cluster` của thư viện, ngoài transaction DB, chờ tối đa 45 giây. Model viết phần lời; thư viện so mọi con số lớn hơn 100 với dữ liệu của cụm. Model lỗi, hết giờ hoặc bài bị từ chối thì dùng câu mẫu của backend. Response thêm `paragraphs`, `requests` (mỗi ngân hàng nhận một đề nghị, kèm định danh đã che) và `drafted_by` (`ai` hoặc `template`); luôn có `requires_staff_review = true`. Đồ thị đổi trước hoặc trong lúc soạn thì trả `409 STALE_COMPONENT`. Chi tiết ở `api/investigation-api.md`, mục 4.
- **Cảnh báo** (risk flag): nhân viên tạo cảnh báo `pending` cho một định danh, chọn mức rủi ro và lý do (`MULTIPLE_REPORTS`, `SHARED_RECIPIENT_ACCOUNT`, `RECENT_REPORTS`, `REPEATED_TRANSFER_PATTERN`). Số vụ hỗ trợ do code đếm. Sau đó duyệt (`approved`), từ chối (`rejected`) hoặc thu hồi (`revoked`). Chỉ cảnh báo đã duyệt, còn hạn và còn vụ hỗ trợ mới hiện ra ngoài.
- **Kiểm tra tài khoản** (`POST /risk-checks/accounts`, ví mô phỏng gọi qua server của frontend): trả `warn` hoặc `no_match`, không bao giờ trả "an toàn". Không lưu yêu cầu. Có cảnh báo thì kèm `appeal_reference` có chữ ký, hạn 30 ngày.
- **Khiếu nại**: chủ tài khoản gửi `POST /appeals` với `appeal_reference`, email và lời trình bày (20 đến 5.000 ký tự), nhận mã `GV-APL-...`. Nhân viên chấp nhận thì cảnh báo bị thu hồi ngay; từ chối thì cảnh báo giữ nguyên.
- **Đối soát**: vụ bị xóa hoặc hết hạn thì cảnh báo không còn vụ hỗ trợ bị thu hồi, định danh không còn dùng bị xóa.

## 5. AI trong backend

| Việc | Có gọi AI | Khi AI không trả lời được |
|---|---|---|
| Đọc ảnh chứng cứ | Có | `503 MODEL_UNAVAILABLE`, không ghi gì, người dùng thử lại |
| Đọc văn bản dán (cùng lần đọc ảnh) | Có | Lô chỉ có văn bản: chỉ lọc bằng code, `200` và một dòng log cảnh báo. Lô có ảnh: như đọc ảnh |
| Chọn câu hỏi bổ sung | Có, chờ tối đa 45 giây | Câu mẫu của code cho tối đa 2 chỗ thiếu gấp nhất, `written_by = "rules"` và một dòng log cảnh báo |
| Kiểm tra tin nhắn và ảnh | Có | Chỉ dùng 4 luật sàn của thư viện; `checked_by = "rules"` và một dòng log cảnh báo |
| Lời kể | Có | Kế hoạch chỉ có các việc bắt buộc; `planned_by = "rules"` và một dòng log cảnh báo |
| Checklist, việc cần làm khi xác nhận, hồ sơ PDF | Không, dùng code của thư viện | |
| Tóm tắt cho bàn điều tra | Có | Câu mẫu của backend; `drafted_by = "template"` và một dòng log cảnh báo |
| Điểm khẩn | Không, dùng code của backend | |

- AI chỉ đọc, phân loại và chọn việc từ tập kiến thức có nguồn. Tiền, hạn, quyền và trạng thái do code quyết định. Mọi thứ AI đọc được chỉ là gợi ý; người dùng phải xác nhận.
- Model đọc ảnh không có công cụ. Agent chọn việc chỉ thấy số, giờ và mã enum, không thấy chữ trong ảnh hay lời kể gốc.
- Model mặc định `gpt-6.1-terra` của OpenAI, gọi với `store: false`. Gửi cho model: ảnh chứng cứ (đã thu nhỏ, xóa EXIF), văn bản dán làm chứng cứ (tối đa 5 văn bản, 4.000 ký tự đầu mỗi văn bản), tin nhắn cần kiểm tra và lời kể. Agent chọn câu hỏi chỉ thấy số tiền, giờ, enum và id. Không gửi: thông tin trong form người trình báo (họ tên, số điện thoại, địa chỉ, ngày sinh, CCCD).
- Trần chi tiêu và chỗ backend gọi thư viện: mục 11.

## 6. Dữ liệu

| Bảng | Phần sở hữu | Lưu gì |
|---|---|---|
| `cases` | casework | Trạng thái, vai trò, thông tin người nhà làm hộ, lời kể, giờ xảy ra, điểm khẩn, đồng ý, hạn 24 giờ, mã băm của case token |
| `evidence` | casework | Thông tin ảnh, văn bản dán, trạng thái đọc, mã lỗi, ghi chú bill giả (`reader_notes`) |
| `extracted_fields` | casework | Trường đọc được hoặc người dùng nhập, giá trị đã xác nhận |
| `transactions` | casework | Chiều tiền, số tiền, giờ, mã giao dịch, ngân hàng, tên người nhận, đã xác nhận chưa |
| `followup_questions` | casework | Tối đa 3 câu hỏi mỗi vụ. Mỗi câu có trường đích (`target_field`), id giao dịch đích, mã chỗ thiếu của thư viện (`gap_code`), `allow_upload`, ai viết (`written_by`) |
| `action_items` | casework | Việc cần làm, mức gấp, hạn, nguồn (`sources`), trạng thái |
| `generated_documents` | casework | PDF đã tạo, dữ liệu dùng để tạo và mã băm của dữ liệu đó (để báo đơn đã cũ) |
| `entities` | casework | Định danh (tài khoản, số điện thoại, link): mã băm HMAC và giá trị đã che, không lưu giá trị rõ |
| `case_entities` | casework | Nối vụ với định danh, kèm vai trò |
| `risk_flags` | risk_registry | Cảnh báo, lý do, số vụ hỗ trợ, trạng thái duyệt |
| `appeals` | risk_registry | Khiếu nại |
| `idempotency_keys` | core | Response đã trả theo `Idempotency-Key`, giữ 24 giờ |

- DB mới: `alembic/schema.sql`, chạy qua `scripts/init_db.py`. DB đang có dữ liệu: các file trong `alembic/upgrades/` (002 đến 005), xem mục 12.
- Thông tin người trình báo lưu thành trường đã xác nhận trong `extracted_fields`: `victim.full_name`, `victim.phone`, `victim.address`, `victim.date_of_birth`, `victim.id_number`, `victim.id_issued_on`, `victim.id_issued_by`.
- Trường, giao dịch, việc cần làm, cảnh báo và khiếu nại có cột `version` tự tăng khi sửa; đó là giá trị của `ETag` và `If-Match`.

## 7. Bảo mật và giới hạn

- **Đăng nhập:** case token chỉ trả một lần khi tạo vụ, DB chỉ lưu mã băm. Token nhân viên, khóa đối tác và khóa MCP khai trong `.env` (`STAFF_CREDENTIALS`, `PARTNER_CREDENTIALS`, `MCP_CREDENTIALS`); mỗi khóa ít nhất 32 ký tự và không trùng nhau. Scope nhân viên: `console:read`, `risk:review`, `appeal:review`.
- **Che dữ liệu:** bàn điều tra không trả tên, số điện thoại của nạn nhân, ảnh hay lời kể; số tài khoản, số điện thoại và link chỉ hiện dạng đã che. API công khai (kiểm tra tài khoản, khiếu nại, kiểm tra tin nhắn) còn không trả cả id vụ.
- **Log:** tự xóa token, khóa, link, email và dãy số dài như số điện thoại, số tài khoản. Không log ảnh, nội dung tin nhắn hay lời kể.
- **Giới hạn tần suất:** endpoint công khai 30 request mỗi phút mỗi IP (cho dồn tối đa 10), tính riêng từng loại request; khóa đối tác 60 request mỗi phút (dồn 20). Vượt trần trả `429` kèm `Retry-After`. Bộ đếm nằm trong bộ nhớ của từng tiến trình, khởi động lại thì đếm lại.
- **`Idempotency-Key`:** gửi lại cùng khóa và cùng body thì nhận lại đúng response cũ, việc không bị làm lại; cùng khóa khác body trả `409 IDEMPOTENCY_KEY_REUSED`; thiếu khóa trả `400`.
- **`If-Match`:** thiếu trả `400`; version cũ trả `409 STALE_RESOURCE`. Response trả `ETag` mới.
- **Kích thước request:** mặc định 256 KiB; văn bản chứng cứ 110 KiB; tải ảnh 52 MiB; ảnh kiểm tra tin 5,5 MiB. Vượt trả `413 REQUEST_TOO_LARGE`.
- **CORS:** chỉ các địa chỉ trong `CORS_ALLOWED_ORIGINS`; không nhận `*`.
- **Header:** mọi response có `X-Content-Type-Options: nosniff` và `Cache-Control: no-store`.
- **Lỗi 500:** chỉ trả câu chung và `request_id`; không có stack trace, câu SQL hay nội dung từ nhà cung cấp AI.

## 8. Vận hành

- **Worker** (`python -m app.worker`), mỗi `WORKER_INTERVAL_SECONDS` (mặc định 300 giây): xóa vụ hết hạn cả trong DB và file, đối soát cảnh báo, xóa bản ghi idempotency hết hạn.
- **File:** lưu ở `STORAGE_LOCAL_ROOT`. Ảnh nguồn và PDF mở qua link có chữ ký `GET /api/v1/files/{token}`, hạn 300 giây. `STORAGE_PUBLIC_BASE_URL` là địa chỉ để trình duyệt mở được link. Cấu hình S3 có trong `.env.example` nhưng chưa dùng.
- **PDF:** backend tự dựng PDF, cần font TrueType có tiếng Việt ở `PDF_FONT_PATH` (image Docker dùng DejaVu Sans). Chữ căn trái.
- **MCP:** `python -m app.interfaces.mcp`, chỉ chạy qua stdio, cần `MCP_CLIENT_KEY`. `check_recipient_account` chờ tối đa 5 giây, `check_message_scam` 45 giây.
- **Docker:** `docker-compose.yml` ở gốc repo có `backend`, `worker` và `frontend` (profile riêng). Image chạy bằng user không phải root và không chứa file `.env`. Volume `giovang-data` giữ file chứng cứ và sổ chi tiêu AI.

## 9. Kiểm thử

- `uv run pytest -q`: 1393 passed, 5 skipped. 1 test cần PostgreSQL thật (`FOUNDATION_TEST_DATABASE_URL`); 4 test quyền file POSIX tự bỏ qua trên Windows.
- Test chạy không cần mạng: repository trong bộ nhớ thay DB, `FakeClient` thay model.
- Test kiến trúc giữ luật dự án: không comment hay docstring, không import chéo giữa các phần, không event, queue hay SSE, một khuôn response, route khớp tài liệu, model khớp `schema.sql`.
- Chưa kiểm: truy vấn trên PostgreSQL thật, model thật, worker chạy với DB thật.
- `uv run ruff check .`: còn 1 lỗi có từ trước ở `scripts/init_db.py`.

## 10. Cho C

### 10.1 Thay đổi API khi nối thư viện agent

| Endpoint | Thay đổi |
|---|---|
| `GET /emergency-checklist` | Mỗi việc có `sources`. Mã việc mới: `stop_transfers`, `call_bank_hotline`, `keep_evidence`, `report_police`; với `?scenario=wrong_transfer` là `WRONG_TRANSFER_1` tới `WRONG_TRANSFER_4`. Mã cũ như `STOP_FURTHER_PAYMENT` không còn |
| `POST /scam-checks/message` | Thêm `advice`, `categories`, `guidance`, `sources`, `checked_by`. `reasons` là nhãn ngắn của `categories`, ví dụ "Đòi nộp phí để rút tiền" |
| `POST /scam-checks/image` (mới) | Multipart, một trường `file` (PNG hoặc JPEG, tối đa 5 MiB). `data` cùng khuôn với kiểm tra tin. Lỗi: `413` ảnh quá lớn, `415` sai loại hoặc ảnh hỏng, `422` thiếu `file` |
| `POST /cases/{id}/processing` | Thêm `failed_evidence_count`. Mọi ảnh được đọc trong một lần gọi AI |
| `GET /cases/{id}/review` | Thêm `notes: [{evidence_id, kind, message}]`. Hiện chỉ có `kind = "claimed_receipt"`: ảnh biên lai trong tin nhắn có thể là bill giả, nên không thành giao dịch |
| `GET /cases/{id}/action-items` | Mỗi việc có `sources`; việc gấp có `due_at`. `rule_code` mới, ví dụ `call_bank_hotline:VCB` |
| `PUT /cases/{id}/narrative` (mới) | Body `{"content": "..."}`, 1 đến 5.000 ký tự. Trả `{items, activity, planned_by}` |
| `POST /cases/{id}/documents` | Hình dạng không đổi. PDF theo mẫu đơn trình báo và Mẫu 08/TKTC. Đơn trình báo và đơn tra soát tạo trước bản này hiện `is_stale: true`. Đơn in thêm ngày sinh, CCCD, ngày cấp, nơi cấp và địa chỉ khi form người trình báo có |
| `PUT /cases/{id}/reporter` (mới) | Body `{full_name, phone, address?, date_of_birth?, id_number?, id_issued_on?, id_issued_by?}`, ngày dạng `YYYY-MM-DD`. Trả giá trị đã chuẩn hóa. Sai giá trị trả `422 FIELD_VALUE_INVALID`, mỗi ô sai một dòng `details` |
| `GET /cases/{id}/follow-up-questions` | Mỗi câu có thêm `target_field`, `transaction_ids`, `allow_upload`, `written_by` (`ai` hoặc `rules`). Không còn 3 câu cố định về tài khoản nhận, họ tên, số điện thoại |
| `PUT .../follow-up-questions/{question_id}/answer` | `answer.value` theo kiểu của `target_field` và được ghi vào giao dịch. Giao dịch đã bị xóa trả `409 INVALID_CASE_STATE` với `details[0].code = "TRANSACTION_NOT_FOUND"` |
| `POST /cases/{id}/confirm` | Chỉ bắt buộc họ tên và số điện thoại người trình báo (`details[].field` là `reporter.full_name`, `reporter.phone`). Tài khoản nhận không còn bắt buộc |
| `GET /cases/{id}/review` | `required_field_keys` là `["victim.full_name", "victim.phone"]`. Văn bản dán có thể sinh giao dịch, `evidence_id` là id văn bản |

Thời gian chờ:

| Endpoint | Thường mất | Backend dừng sau | Timeout phía client |
|---|---|---|---|
| `POST /processing` | 20 đến 90 giây | 120 giây cho phần đọc, thêm 45 giây cho phần chọn câu hỏi | 180 giây, như A ghi |
| `PUT /narrative` | 10 đến 40 giây | 90 giây, trả kế hoạch mặc định | 100 giây |
| `POST /scam-checks/*` | 5 đến 10 giây | Chưa có trần tổng (mục 13) | 90 giây |

### 10.2 Hai trường báo AI không chạy

- **`checked_by`** (kiểm tra tin nhắn và ảnh): `ai` hoặc `rules`. `rules` nghĩa là không gọi được AI, kết quả chỉ dựa trên 4 luật sàn của thư viện. Nên hiện câu "Chưa kiểm tra được bằng AI, kết quả chỉ dựa trên vài mẫu lừa đảo phổ biến."
- **`planned_by`** (lời kể): `ai`, `rules` hoặc `null`. `rules` nghĩa là AI không trả lời được và danh sách chỉ có các việc bắt buộc; cho người dùng gửi lại sau. `null` khi vụ chưa `ready`.

Không có AI, 4 tin mẫu ở mục 5 tài liệu của A ra kết quả khác. Đã chạy thử:

| Tin | Có AI (theo A) | Không có AI |
|---|---|---|
| Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé | Đáng ngờ hoặc nguy hiểm, có 4 bước | `low`, không có 4 bước |
| Chị cần nộp 12 triệu để rút tiền về tài khoản | Nguy hiểm | `high` |
| Bên em chuyên hỗ trợ lấy lại tiền bị lừa, phí 10% sau khi thu hồi | Nguy hiểm | `high` |
| Chiều nay đi ăn không? | Chưa thấy dấu hiệu | `low` |

Trước khi quay video, kiểm tra một tin và xem `checked_by` phải là `ai`.

### 10.3 Khác với `agent/docs/integration-frontend.md`

Tài liệu của A viết trước khi backend làm xong. Những chỗ sau đã đổi:

- **Mục 7, ghi chú của AI:** mỗi phần tử `notes` có thêm `kind`. Ảnh có ghi chú luôn nằm trong `source_images`.
- **Mục 8, "AI đã làm gì":** trường tên là `activity`, không phải `events`. Có thêm `planned_by`.
- **Mục 8, lời kể:** AI chỉ lập lại kế hoạch khi vụ `ready`. Lời kể gửi trước khi xác nhận chỉ được lưu, và xác nhận vụ không gọi AI; nếu đã gửi trước thì gửi lại sau khi vụ `ready`. `allowed_actions` chưa có mục cho lời kể, nên dựa vào `status = "ready"`.
- **Mục 9, hồ sơ:** mục "Diễn biến sự việc" là lời kể người dùng đã gửi, không do AI viết. Chưa có lời kể thì đơn dùng câu mẫu.
- **Mục 12, lỗi đọc ảnh:**
  - `200` với `failed_evidence_count > 0`: một số ảnh không đọc được, có `processing_status = "failed"` và `error_code = "UNSUPPORTED_MEDIA_TYPE"` trong `GET /evidence`; các ảnh khác vẫn được đọc. Nhắc người dùng chụp lại ảnh đó.
  - `422 FIELD_VALUE_INVALID`: AI trả sai khuôn, mọi ảnh của lần đọc đó chuyển `failed`. Dùng nút thử lại cho từng ảnh.
- **Lỗi mới của lời kể:** `409 STALE_RESOURCE` khi giao dịch bị sửa trong lúc AI đang lập kế hoạch (tải lại rồi gửi lại); `409 INVALID_CASE_STATE` khi vụ đã đóng.

## 11. Cho A

### 11.1 Chỗ gọi thư viện

| Việc | File backend | Hàm thư viện | Gọi model |
|---|---|---|---|
| Đọc ảnh | `app/platform/llm/giovang.py` | `reader.read_case`, `tools.to_case_records` | Có |
| Kiểm tra tin nhắn và ảnh | `app/features/safety/service.py` | `checker.check_message` | Có |
| Checklist | `app/features/safety/service.py` | `tools.build_plan([], now=...)`, `checker.MISTAKEN_TRANSFER_GUIDANCE`, `knowledge.source_refs` | Không |
| Kế hoạch khi xác nhận vụ | `app/features/casework/infrastructure/agent_plan.py` | `tools.build_plan` | Không |
| Lời kể | `agent_plan.py`, hàm `narrative_plan` | `orchestrator.advance` với `narrative_submitted` | Có |
| Hồ sơ PDF | `app/features/casework/infrastructure/agent_documents.py` | `tools.build_documents`, `report_text`, `dispute_text` | Không |
| Câu hỏi bổ sung | `app/features/casework/infrastructure/agent_questions.py` | `orchestrator.choose_questions`, `tools.find_gaps`, `tools.askable_gaps` | Có |
| Tóm tắt cho bàn điều tra | `app/features/investigation/infrastructure/agent_brief.py` | `cluster.summarize_cluster` | Có |

- Mọi lời gọi có model chạy qua `run_blocking` trong `app/platform/llm/runner.py`, trên pool luồng riêng (`AI_MAX_CONCURRENCY`, mặc định 8). Client được tạo mới cho mỗi lần gọi.
- Backend tự tạo client trong `runner.py`, hàm `model_client`: `RoutingClient(openai=OpenAIResponsesClient(read_timeout=<timeout của backend> - 5))`. DeepInfra và Bedrock trong `RoutingClient` dùng timeout mặc định của thư viện.
- Model lấy từ `config.model_for(...)`, tức các biến `GIOVANG_READER_MODEL`, `GIOVANG_AGENT_MODEL`, `GIOVANG_CHECKER_MODEL`.

**Khi làm gateway:** backend không gọi `llm.default_client()`, nên gateway đặt trong `default_client()` không có tác dụng với backend. Cho B một hàm tạo client nhận read timeout; B chỉ cần sửa `model_client` trong `runner.py`.

### 11.2 Hai sổ chi tiêu

| Sổ | Dùng cho | Trần mỗi ngày |
|---|---|---|
| `GIOVANG_USAGE_LOG` | Đọc ảnh, lời kể | `GIOVANG_DAILY_BUDGET_USD`; không đặt thì thư viện dùng 1 USD |
| `checker-usage.jsonl`, cùng thư mục với sổ trên | Kiểm tra tin nhắn và ảnh (endpoint công khai) | `SCAM_CHECK_DAILY_BUDGET_USD`, mặc định 1 USD |

Chi tối đa mỗi ngày là tổng hai trần. Trần 40 lần gọi mỗi vụ chỉ áp cho sổ thứ nhất.

### 11.3 Backend dựa vào các hành vi này của thư viện

Test của B chạy với code thật của thư viện nên bắt được một phần, không phải tất cả. Đổi các chỗ sau thì báo B:

- **Bộ đọc:** dòng có nghi ngờ `DoubtReason.CLAIMED_RECEIPT` thành ghi chú bill giả; dòng có vai trò `unrelated` hoặc `duplicate` bị bỏ; ảnh nguồn lấy từ `Transaction.source_image_ids` và `Contact.value.source_image_id`; cảnh báo ảnh hỏng có dạng `image:<id>:unreadable`.
- **Kiểm tra tin:** `ScamVerdict.source == "rules"` nghĩa là model không trả lời được. Ảnh hỏng ném `ValueError`, backend trả `415`.
- **Lời kể:** backend đặt `planned_by = "rules"` khi `AgentResult.events` có sự kiện `AgentEventKind.ERROR` hoặc `state.narrative` là `None`. Backend dùng `result.state.plan` và bỏ qua `new_questions`.
- **Câu hỏi bổ sung:** backend dựng `CaseState` từ giao dịch, chứng cứ và câu hỏi trong DB rồi gọi `choose_questions` (hàm mới trong `orchestrator/questions.py`, chạy vòng lặp agent với trigger `questions_needed`, không đọc lại ảnh). Hàm ném `LLMError` khi model lỗi hoặc hết ngân sách; backend bắt lỗi này và dùng câu mẫu. `Question.field` được đổi thành trường của backend: `transaction_ref` thành `transaction_code`, `own_bank` thành `bank_name`, `counterparty_account` và `counterparty_bank` thành `counterparty_account`. Câu có `field = "role"` lưu `allow_upload = false`. Giao dịch đã xác nhận thì mọi trường là `confirmed`; giao dịch đã có tài khoản nhận, hoặc vụ có đúng một tài khoản nhận đọc được, thì không có chỗ thiếu về tài khoản. Câu trong DB được nạp lại thành `Question(id="q-<sequence_no>")` để thư viện đếm đủ 3 câu.
- **Việc "Kiểm tra số dư":** backend không truyền `reader_doubts` của giao dịch thật. Vụ có ghi chú bill giả thì backend thêm một dòng đánh dấu (`role = unrelated` đã xác nhận, `reader_doubts = [claimed_receipt]`) để `build_plan` thêm `check_real_balance`.
- **Hồ sơ:** backend tách kết quả của `report_text` và `dispute_text` thành các mục PDF theo các dòng tiêu đề "1. Thông tin chung" tới "6. Đề nghị", "1. Loại đề nghị", "2. Thông tin giao dịch", "3. Nội dung đề nghị". Dòng đầu (quốc hiệu) làm tiêu đề PDF.
- **Mức gấp:** `PlanItem.priority` 1, 2, 3 thành 90, 60, 30 trừ thứ tự trong nhóm (không dưới 80, 50, 0). `PlanItem.id` thành `rule_code`.

### 11.4 Khác với `agent/docs/integration-backend.md`

| Hướng dẫn của A | Backend làm | Lý do |
|---|---|---|
| Bước 1b: chỉ gửi ảnh đang chờ | Gửi kèm ảnh đã xử lý làm bối cảnh; chỉ tạo giao dịch có nguồn là ảnh mới | Giữ bối cảnh khi người dùng tải ảnh nhiều lần |
| Bước 2: gộp hai dòng lệch tối đa 2 phút | Thêm điều kiện hai dòng thuộc hai chứng cứ khác nhau | Hai lần chuyển cùng số tiền trên một sao kê không bị gộp |
| Bước 3: kiểm tra tin bằng thư viện | Làm đúng, thêm `checked_by` và log cảnh báo | |
| Bước 4b: viết lại `casework/domain/action_plan.py` | Gọi thư viện ở `infrastructure/agent_plan.py` | Domain của B chỉ được import thư viện chuẩn |
| Bước 6.4: xác nhận vụ gọi AI nếu đã có lời kể | Không gọi; chỉ `PUT /narrative` gọi AI, ngoài transaction | Không giữ khóa DB trong 10 đến 30 giây |
| Bước 6: trả `events` | Trả `activity` và `planned_by` | Luật của B cấm khái niệm event |
| Bước 7: model viết mục diễn biến | Dùng lời kể người dùng đã gửi, không gọi model | Luật của B: chỉ dữ liệu người dùng đã xác nhận được vào PDF |
| Bước 7: thêm cột `transactions.counterparty_account` | Chưa thêm. Vụ có đúng một tài khoản nhận đã xác nhận thì ghi tài khoản đó cho mọi lần chuyển đi; nhiều tài khoản thì chỉ liệt kê | Kịp hạn |
| `VISION_TIMEOUT_SECONDS=90` | 120 | Một lần đọc tới 10 ảnh |

Đã dùng thêm: `orchestrator.choose_questions` (câu hỏi do agent chọn) và `CaseText` (văn bản dán đọc cùng ảnh). Chưa dùng: `new_questions` của `advance`, `prepare_documents` có model, `cluster.group_cases` và `cluster.case_from_state` (backend tự gom cụm trên đồ thị), `tools.case_urgency`, `on_event`.

## 12. Deploy

Hướng dẫn từng bước, đủ biến môi trường và cách xử lý lỗi: [deploy.md](deploy.md).
1. **Database.** Repo không có bảng ghi migration đã chạy, nên kiểm bằng tay:

   ```sql
   SELECT
     to_regclass('public.idempotency_keys') IS NOT NULL AS has_002,
     EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'action_items' AND column_name = 'sources') AS has_003,
     EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'transactions' AND column_name = 'suggested_transaction_code') AS has_004,
     EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'followup_questions' AND column_name = 'target_field') AS has_005;
   ```

   Backup trước. Chạy theo thứ tự mọi file còn thiếu: `002_idempotency_and_versioning.sql`, `003_agent_integration.sql`, `004_transaction_code_sources.sql`, `005_agent_follow_up_questions.sql` trong `alembic/upgrades/`. Các file chạy trong transaction và dùng `IF NOT EXISTS`; mỗi file có bản `.down.sql` để gỡ. `005` thêm 5 cột vào `followup_questions`, giữ `UNIQUE (case_id, sequence_no)` và `sequence_no` 1 đến 3. Câu hỏi cố định tạo trước `005` có `target_field = NULL`: người dùng chỉ bỏ qua được, và chúng vẫn chiếm chỗ trong 3 câu. Không chạy `scripts/init_db.py` trên DB đang có dữ liệu.
2. **`backend/.env`** (danh sách đủ ở `backend/.env.example`): `OPENAI_API_KEY`, `GIOVANG_MODEL_ID_GPT_6_1_TERRA=gpt-6.1-terra`, `VISION_PROVIDER=giovang`, `GIOVANG_DAILY_BUDGET_USD`, `SCAM_CHECK_DAILY_BUDGET_USD`, `CORS_ALLOWED_ORIGINS` gồm địa chỉ frontend (ví dụ `["http://localhost:3000"]`), `STORAGE_PUBLIC_BASE_URL` là địa chỉ công khai của backend, cùng DB, `SIGNING_SECRET`, `ENTITY_FINGERPRINT_SECRET` và các khóa nhân viên, đối tác.
3. **Chạy** ở gốc repo: `docker compose up -d --build` (chạy backend và worker). Frontend nằm trong profile riêng: `docker compose --profile frontend up -d --build`, sau khi C viết `frontend/Dockerfile`. Đã build và chạy thử backend; worker chưa chạy thử vì cần DB.
4. **Kiểm sau deploy:** từ thư mục `backend`, chạy `uv run python scripts/smoke_deploy.py https://<địa-chỉ-backend>`. Script tự làm và in ĐẠT/KHÔNG ĐẠT cho từng mục:
   - `GET /health/ready` (có kết nối DB);
   - checklist có nguồn;
   - 4 tin mẫu, `checked_by` phải là `ai`;
   - trọn ca chị Lan: 6 ảnh, form người trình báo, câu hỏi bổ sung, xác nhận ra thiệt hại 6.440.000đ;
   - việc cần làm có nguồn, lời kể làm AI chọn thêm việc, 3 PDF tải được.

   Script tự xóa vụ thử. Tốn khoảng 0,08 USD tiền model, mất 2 đến 4 phút. Cần mạng tới backend và thư mục `agent/eval/images/lan` trong repo.
5. Backend đứng sau reverse proxy thì xem ghi chú trong `.env.example` ở gốc repo, để giới hạn tần suất tính theo IP người dùng.

## 13. Chưa làm và giới hạn

- Gateway và chuyển dự phòng giữa nhiều nhà cung cấp model: A làm trong thư viện (xem 11.1).
- Kiểm tra tin nhắn chưa có trần tổng thời gian. Mỗi lần gọi model chờ tối đa `AI_CHECKER_TIMEOUT_SECONDS` trừ 5 giây (35 giây), nhưng thư viện có thể gọi lại khi đầu ra sai khuôn hoặc lỗi mạng.
- Khi request hết thời gian, luồng gọi model vẫn chạy tới khi lời gọi đang chờ hết hạn, và vẫn tính tiền.
- Chưa có endpoint nhập giao dịch bằng tay. AI lỗi thì `POST /processing` trả `503` và vụ không có giao dịch.
- Dòng bộ đọc gắn `unrelated` bị bỏ hẳn; người dùng không bật lại được.
- Thông tin người nhà làm hộ (F-14) được lưu nhưng chưa in vào hồ sơ PDF.
- Chưa có endpoint đóng vụ (`closed`).
- Câu hỏi bổ sung:
  - Bảng `transactions` không lưu độ chắc chắn từng trường hay nghi ngờ của bộ đọc, nên agent chỉ thấy chỗ thiếu (mã giao dịch, ngân hàng, tài khoản nhận) và giờ ở tương lai. Câu "có phải khoản thuộc vụ không" (`role`) đã có đường trả lời nhưng hiện chưa phát sinh từ dữ liệu của backend.
  - Trả lời câu `role` chỉ được lưu; backend chưa có cột vai trò, người dùng loại khoản đó bằng cách không xác nhận giao dịch.
  - Câu trả lời về ngân hàng nhận cần cả số tài khoản (`counterparty_account`), vì backend lưu tài khoản nhận dưới dạng mã băm của cặp ngân hàng và số tài khoản.
  - Câu hỏi trỏ tới giao dịch đã bị xóa (do xóa ảnh) vẫn chiếm chỗ; người dùng phải bỏ qua.
  - Hết 45 giây thì dùng câu mẫu, nhưng luồng gọi model vẫn chạy tới khi lời gọi đang chờ hết hạn.
- Form người trình báo chưa có `GET` riêng; giao diện đọc lại các trường `victim.*` trong `GET /review`.
- Tóm tắt cho bàn điều tra:
  - Kiểu lừa và kênh liên lạc chưa được đưa cho thư viện (backend chưa lưu ở dạng mã), nên model luôn thấy `unknown`.
  - Backend đọc từng vụ trong component một lần để lấy giao dịch; component rất lớn sẽ chậm.
  - Phần lời mẫu của thư viện trong `requests` viết "nhiều vụ" kể cả khi tài khoản chỉ có trong một vụ.
  - Hết 45 giây thì trả câu mẫu, nhưng luồng gọi model vẫn chạy tới khi lời gọi hết hạn.
  - Thư viện thêm hai trường tùy chọn cho việc này: `ClusterLink.ref` (backend gửi `entity_id`, không vào prompt) và `ClusterSummary.request_paragraphs`.
- Giới hạn tần suất đếm trong bộ nhớ của từng tiến trình, không dùng chung giữa nhiều tiến trình.
- `api/investigation-api.md` còn nhắc `triage_queue/scoring.py`. Code thật tính điểm ở `casework/domain/urgency.py`.
- Chưa có dữ liệu demo nạp sẵn: `seed/demo_accounts.py`, `seed/demo_cases.py` và `tests/e2e_lan_case.py` còn rỗng. Ca chị Lan (thiệt hại 6.440.000đ) được kiểm bằng test acceptance với kết quả đọc ảnh giả lập, chưa chạy với 6 ảnh thật.
- Chưa có CI: `.github/workflows/deploy.yml` còn rỗng.
