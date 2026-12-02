# Làm giao diện Giờ Vàng (cho C)

Giao diện gọi API của B (nhánh `feat/hackathon-runnable-backend`). Cách gọi API (envelope, case token,
`Idempotency-Key`, `If-Match`, mã lỗi, hàm `apiFetch` mẫu) đã có trong `backend/docs/frontend-integration.md`; đọc file đó
trước. Tài liệu này ghi màn nào cần làm, hiện dữ liệu AI ra sao và dùng câu chữ nào.

Một số trường chỉ có sau khi B nối thư viện agent (ghi "sau bước N của B", theo `agent/docs/integration-backend.md`).
Danh sách đầy đủ các trường và endpoint mới nằm ở mục 14 của tài liệu đó. Trường chưa có thì ẩn phần đó, đừng chặn cả
màn. Thư mục `agent/contract/` mô tả dữ liệu bên trong thư viện; C không cần
đọc, vì hợp đồng của C là API của B.

## 1. Thứ tự làm

Người dùng là người vừa bị lừa, đang hoảng. Mỗi màn chỉ có một nút chính, chữ to, câu ngắn, làm cho điện thoại trước.

| Ưu tiên | Màn | Endpoint của B |
|---|---|---|
| P0 | Màn đầu: việc làm ngay | `GET /emergency-checklist` |
| P0 | Kiểm tra tin nhắn | `POST /scam-checks/message` |
| P0 | Tạo vụ, gửi ảnh, chờ đọc | `POST /cases`, `POST /cases/{id}/evidence/images`, `POST /cases/{id}/evidence/text`, `POST /cases/{id}/processing` |
| P0 | Xem lại và xác nhận | `GET /review`, `PATCH /fields/{id}`, `PATCH /transactions/{id}`, câu hỏi bổ sung, `POST /confirm` |
| P0 | Việc cần làm | `GET /action-items`, `PATCH /action-items/{id}`, `GET /timeline` |
| P0 | Hồ sơ PDF | `POST /documents`, `GET /documents`, `GET /documents/{id}/content` |
| P1 | Kể thêm để AI gợi ý việc | `PUT /cases/{id}/narrative` (sau bước 6 của B) |
| P1 | Kiểm tra ảnh chụp tin nhắn | `POST /scam-checks/image` (nếu B làm) |
| P1 | Bàn điều tra cho nhân viên | `/console/*` |
| P1 | Ví mô phỏng: cảnh báo trước khi chuyển | `POST /risk-checks/accounts` qua route phía server |

Nếu thiếu thời gian, làm hết P0 trước. Video chấm cần đi trọn: màn đầu, gửi ảnh, xác nhận, việc cần làm, hồ sơ, kiểm
tra tin nhắn.

## 2. Ghi chú khi dùng Next.js

- **Biến môi trường.** Hàm mẫu của B dùng `import.meta.env.VITE_API_ORIGIN` (cú pháp của Vite). Với Next.js, dùng
  `process.env.NEXT_PUBLIC_API_ORIGIN`.
- **CORS.** Ví dụ trong tài liệu của B cho phép `http://localhost:5173` (cổng của Vite). Next.js chạy ở cổng 3000, nên
  nhờ B thêm `http://localhost:3000` và miền thật của frontend vào `CORS_ALLOWED_ORIGINS`.
- **Thời gian chờ.** `POST /processing` có thể mất 30 giây tới 3 phút. Dùng `AbortController` với 180 giây. Mất mạng
  thì gửi lại với **cùng** `Idempotency-Key`. Không tự gửi lại `POST /cases`.
- **Token.** Case token chỉ giữ trong bộ nhớ hoặc `sessionStorage`. Không đưa token vào URL hay log.
- **Khóa đối tác.** Partner key chỉ nằm ở server (Route Handler) và không bao giờ đặt tên `NEXT_PUBLIC_*`.
- **Dockerfile.** `frontend/Dockerfile` đang rỗng. C viết file này (Next.js, cổng 3000). B đã có mẫu compose trong tài
  liệu cho B, mục 8.

## 3. Quy tắc hiển thị chung

- **Tiền:** API trả số nguyên đồng. Hiện `6.440.000đ`, dùng `new Intl.NumberFormat("vi-VN").format(n) + "đ"`.
- **Giờ:** API trả giờ UTC. Hiện giờ Việt Nam ngắn gọn như `14:48 29/11`, dùng `timeZone: "Asia/Ho_Chi_Minh"`.
- **Ngân hàng:** API trả mã. Đổi sang tên theo bảng dưới; mã lạ thì hiện nguyên.
- **Không hiện mã kỹ thuật.** Không hiện chữ tiếng Anh hay mã enum (`outgoing`, `withdrawal_fee`, `rule_code`,
  `call_bank_hotline:VCB`).
- **Nguồn:** dưới mỗi lời khuyên và mỗi việc, hiện một dòng chữ nhỏ dạng "Nguồn: Công an TP.HCM, Ngân hàng Nhà nước và 1
  nguồn khác".
  - Mỗi tên là link tới `url`. Dùng `label`; `label` rỗng thì dùng `org`.
  - Bỏ trùng theo tên, giữ thứ tự, hiện tối đa 2 tên. Bấm "và N nguồn khác" thì mở ra đủ danh sách (tên bài, ngày đăng).
- **Liên hệ của kẻ lừa:** số điện thoại hay link kẻ lừa mà AI đọc từ ảnh thì ghi kèm "(đọc từ ảnh, bạn kiểm lại)".
- **Câu miễn trừ:** luôn hiện `disclaimer` dưới kết quả kiểm tra tin nhắn và cạnh nút mở PDF.
- **Không tự viết câu khuyên.** Chỉ hiện câu từ API, cộng hai câu cố định ở màn đầu (mục 4). Các câu khuyên đã được đối
  chiếu từng câu với bài nguồn (`agent/docs/knowledge-sources.md`).

| Mã | Tên | Mã | Tên | Mã | Tên |
|---|---|---|---|---|---|
| VCB | Vietcombank | MSB | MSB | KLB | KienlongBank |
| BIDV | BIDV | OCB | OCB | NCB | NCB |
| CTG | VietinBank | SCB | SCB | PGB | PGBank |
| AGRIBANK | Agribank | SEAB | SeABank | SGB | Saigonbank |
| TCB | Techcombank | LPB | LPBank | BVB | BVBank |
| MBB | MB | NAB | Nam A Bank | CAKE | Cake |
| ACB | ACB | ABB | ABBANK | TIMO | Timo |
| VPB | VPBank | BAB | Bac A Bank | MOMO | MoMo |
| TPB | TPBank | VAB | VietABank | ZALOPAY | ZaloPay |
| STB | Sacombank | VIB | VIB | VNPAY | VNPAY |
| HDB | HDBank | SHB | SHB | VIETTELMONEY | Viettel Money |
| EIB | Eximbank | | | SHOPEEPAY | ShopeePay |

## 4. Màn đầu: "Vừa chuyển tiền cho kẻ lừa?"

Gọi `GET /emergency-checklist` ngay khi mở. Endpoint không gọi AI nên trả nhanh.

Nội dung, theo thứ tự:

1. **Tiêu đề:** "Vừa chuyển tiền cho kẻ lừa?"
2. **Câu in đậm:** "30 phút đầu khi nghi bị lừa là "khung giờ vàng"." Tiếp theo là câu thường: "Cần nhanh chóng khóa thẻ
   ngân hàng, đổi mật khẩu, gỡ ứng dụng lạ và báo công an."
   - Dòng nguồn: [Công an TP.HCM](https://tuoitre.vn/khi-nghi-ngo-bi-lua-dao-trong-30-phut-dau-nguoi-dan-can-lam-gi-100261009105320182.htm).
3. **Câu tiếp:** "Càng báo sớm, khả năng phong tỏa càng cao; thời gian cứu giao dịch nhiều khi chỉ tính bằng giờ."
   - Dòng nguồn: [Kinh tế Chứng khoán Việt Nam](https://kinhtechungkhoan.vn/bi-lua-chuyen-tien-ngan-hang-ho-tro-tra-soat-va-phong-toa-tai-khoan-nhu-the-nao-1409266.html).
4. **Câu nhắc:** "Đã quá 30 phút vẫn làm ngay 4 việc dưới đây."
5. **Các việc trong `items`:** mỗi việc là một thẻ có số thứ tự, `title` in đậm, `instructions` chữ thường và dòng nguồn
   từ `sources` (sau bước 4 của B).
6. **Nút chính:** "Gửi ảnh để soạn hồ sơ →" đi tới màn tạo vụ.
7. **Nút phụ:**
   - "Kiểm tra một tin nhắn": đi tới màn kiểm tra tin nhắn.
   - "Tôi nhận được tiền lạ": gọi lại checklist với `?scenario=wrong_transfer` và hiện 4 bước trả về.

Câu ở mục 2 và 3 lấy nguyên từ mục K-60 và K-53 trong `agent/src/giovang_agent/knowledge.py`. Nếu sửa câu thì sửa cả
hai nơi.

## 5. Kiểm tra tin nhắn

- **Ô nhập:** ô dán tin nhắn, 1-10.000 ký tự. Gợi ý trong ô: "Dán nguyên văn tin nhắn bạn nhận được". Dòng phụ: "Người
  vừa bị lừa cũng hay bị nhắm lần hai."
- **Gọi:** `POST /scam-checks/message` với `{"content": "..."}`. Sau bước 3 của B, AI mất khoảng 5-10 giây, nên hiện
  "Đang kiểm tra...".
- **Ảnh chụp tin nhắn (P1):** nếu B làm `POST /scam-checks/image`, thêm nút "Hoặc gửi ảnh chụp tin nhắn".

Hiện kết quả, theo thứ tự:

| Phần | Trường | Cách hiện |
|---|---|---|
| Mức rủi ro | `risk_level` | `high`: khung đỏ "Nguy hiểm, rất có thể là lừa đảo". `medium`: khung cam "Đáng ngờ, cần cẩn thận". `low`: khung xanh "Chưa thấy dấu hiệu lừa đảo rõ ràng" |
| Kiểu lừa | `reasons` | Nối bằng dấu chấm phẩy, đặt trong ngoặc sau mức rủi ro. Mảng rỗng thì bỏ |
| Lời khuyên | `advice` (sau bước 3 của B); chưa có thì `recommended_actions` | Đoạn văn thường, 2-3 câu |
| Nếu là "chuyển nhầm" | `guidance` (sau bước 3 của B); chưa có thì tách `wrong_transfer_guidance` theo dòng | Tiêu đề "Nếu bạn nhận được tiền "chuyển nhầm":" rồi danh sách gạch đầu dòng |
| Nguồn | `sources` | Dòng nguồn như mục 3 |
| Miễn trừ | `disclaimer` | Chữ nhỏ, xám |

Mức `low` không có nghĩa là an toàn. Câu miễn trừ của B đã nói điều này, nên luôn hiện nó.

Tin mẫu để thử:

| Tin | Kết quả mong đợi |
|---|---|
| Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé | Đáng ngờ hoặc nguy hiểm, có 4 bước "chuyển nhầm" |
| Chị cần nộp 12 triệu để rút tiền về tài khoản | Nguy hiểm |
| Bên em chuyên hỗ trợ lấy lại tiền bị lừa, phí 10% sau khi thu hồi | Nguy hiểm |
| Chiều nay đi ăn không? | Chưa thấy dấu hiệu |

## 6. Tạo vụ, gửi ảnh, chờ đọc

Luồng theo mục 12 trong tài liệu của B:

1. **Đồng ý và vai trò.** Hỏi "Bạn là người bị lừa hay người nhà đang giúp?", kèm ô đồng ý cho Giờ Vàng đọc ảnh.
2. **Tạo vụ.** `POST /cases` (`consent.version` là `"hackathon-v1"`). Lưu `case.id` và `access_token`.
3. **Gửi ảnh.** Tối đa 10 ảnh mỗi vụ, PNG hoặc JPG, mỗi ảnh tối đa 5 MB. Hiện ảnh nhỏ kèm nút xóa. Ảnh trùng trả về trong
   `duplicates`: ghi "Ảnh này đã gửi rồi". Có thêm ô "Dán tin nhắn biến động số dư" (`POST /evidence/text`).
   - Gợi ý ảnh nên gửi: biên lai chuyển tiền, sao kê, ảnh chụp đoạn chat có số tài khoản hoặc link kẻ lừa gửi.
4. **Đọc ảnh.** `POST /processing` với `Idempotency-Key` mới.
   - Hiện "Giờ Vàng đang đọc ảnh, thường mất 30-60 giây." Ngay dưới đó là 4 việc ở màn đầu, kèm câu "Trong lúc chờ, bạn
     gọi ngân hàng trước."
   - Không làm thanh tiến trình giả, không bịa các bước AI đang làm.
5. **Xong.** Nhận 200 rồi chuyển sang màn xem lại.

## 7. Xem lại và xác nhận

Gọi `GET /review` và `GET /follow-up-questions`.

**Giao dịch** (`transactions`): mỗi giao dịch một thẻ.

- **Dòng chính:** "Chuyển đi 1.500.000đ" hoặc "Nhận vào 260.000đ" (`direction`, `amount_vnd`).
- **Dòng phụ:** giờ (`occurred_at`), ngân hàng của bạn (`bank_name`), người nhận (`counterparty_name`,
  `counterparty_account_masked`), mã giao dịch (`transaction_code`).
- **Ảnh nguồn:** ảnh nhỏ lấy từ `source_images` theo `evidence_id`. URL hết hạn sau 300 giây, khi hết thì gọi lại
  `GET /review`.
- **Nút "Đúng":** `PATCH /transactions/{id}` với `{"confirm": true}` và `If-Match: "<version>"`.
- **Nút "Sửa":** cho sửa số tiền, giờ, chiều tiền, rồi gửi kèm `"confirm": true`.
- **Câu nhắc phía trên danh sách:** "Chỉ các khoản bạn bấm Đúng mới được tính vào thiệt hại. Khoản không phải của vụ
  này thì để nguyên."
- **Thiệt hại tạm tính:** cập nhật theo `totals` mà PATCH trả về.

**Trường** (`fields`): hiện theo nhãn dưới. Nút xác nhận, sửa, bỏ gọi `PATCH /fields/{id}`.

| `field_key` | Nhãn | Ghi chú |
|---|---|---|
| `recipient.account_number` | Tài khoản người nhận tiền | `raw_value` là `{account_number, bank_code}`. Hiện "0987654321 · Techcombank". Cần có ngân hàng mới xác nhận được |
| `recipient.name` | Tên người nhận | |
| `contact.phone` | Số điện thoại kẻ lừa | Ghi "(đọc từ ảnh, bạn kiểm lại)" |
| `contact.url` | Đường link kẻ lừa gửi | Không cho bấm mở link |
| `victim.full_name`, `victim.phone`, `victim.address` | Họ tên, số điện thoại, địa chỉ của bạn | Thường do câu hỏi bổ sung tạo ra |
| `incident.summary` | Chuyện đã xảy ra | |

- **AI chưa chắc:** `confidence` dưới 0,7 thì gắn nhãn nhỏ "AI chưa chắc, bạn xem kỹ".
- **Xung đột:** mục trong `conflicts` thì cho chọn một giá trị.
- **Câu hỏi bổ sung:** hiện `question`, dưới là `reason` chữ nhỏ, một ô trả lời và nút "Bỏ qua".
  - Hiện B hỏi tối đa 3 câu: tài khoản người nhận, họ tên, số điện thoại.
  - Trả lời: `PUT .../answer` với `{"answer": {"value": ...}}`. Bỏ qua: `PUT .../skip`.
- **Ghi chú của AI** (sau bước 1b của B): `notes`, ví dụ "Ảnh biên lai 12.000.000đ trong tin nhắn có thể là bill giả,
  chưa tính vào thiệt hại."
  - Hiện khung vàng phía trên danh sách giao dịch.
  - Đây là cảnh nên quay trong video.
- **Nút "Xong, soạn hồ sơ":** gọi `POST /confirm`. Lỗi `422 CASE_NOT_CONFIRMABLE` thì đọc `error.details`:
  - `QUESTION_PENDING`: cuộn tới phần câu hỏi.
  - `FIELD_CONFLICT`: cuộn tới trường bị xung đột.
  - `FIELD_REQUIRED`: cuộn tới trường còn thiếu (`field` là `field_key`).

## 8. Việc cần làm

Gọi `GET /action-items` và `GET /timeline` sau khi xác nhận.

**Đầu màn:**

- Số lớn "Thiệt hại đã xác nhận: 6.440.000đ", lấy từ `totals.loss_vnd` của timeline.
- Một dòng báo, tính từ lần chuyển cuối (giao dịch `outgoing` có `occurred_at` muộn nhất trong timeline).
  - Còn trong 30 phút, khung đỏ: "Đã 12 phút kể từ lần chuyển cuối, còn 18 phút trong khung giờ vàng: làm ngay các việc
    dưới đây."
  - Quá 30 phút, khung vàng: "Đã 1 giờ 4 phút kể từ lần chuyển cuối, quá khung giờ vàng 30 phút. Vẫn làm ngay các việc
    dưới đây." Dưới là chữ nhỏ "Càng báo sớm, khả năng phong tỏa càng cao" kèm nguồn Kinh tế Chứng khoán Việt Nam.
- Viết thời gian đã trôi: dưới 60 phút ghi "X phút"; dưới 24 giờ ghi "H giờ M phút" (bỏ phần phút nếu bằng 0); từ 24
  giờ trở lên ghi "N ngày".

**Nhóm việc theo `priority`:**

| `priority` | Nhóm |
|---|---|
| từ 80 | 🔴 Làm ngay |
| 50-79 | 🟠 Trong hôm nay |
| dưới 50 | ⚪ Khi có thời gian |
| `status` là `done` | ✅ Đã làm (cuối danh sách) |
| `status` là `skipped` | Đã bỏ qua (thu gọn) |

- **Thứ tự:** trong mỗi nhóm giữ thứ tự API trả về.
- **Đếm ngược:** chỉ ghi trên đầu nhóm "Làm ngay", dạng "🔴 Làm ngay · còn 18 phút".
  - Tính từ `due_at` sớm nhất của các việc chưa làm, làm tròn lên. Quá hạn thì ghi "đã quá hạn".
  - Cập nhật mỗi 30 giây.
- **Không in giờ trên từng việc.** Nhóm "Trong hôm nay" không đếm ngược.

**Mỗi việc:**

- Ô đánh dấu, `title` in đậm, `instructions` chữ nhỏ (ẩn khi đã làm), rồi dòng nguồn từ `sources` (sau bước 4 của B).
- Đánh dấu xong: `PATCH /action-items/{id}` với `{"status": "done"}` và `If-Match: "<version>"`.
- Nút "Bỏ qua": `{"status": "skipped"}`.
- Lỗi `409 STALE_RESOURCE`: tải lại danh sách.

**Ô "Kể thêm vài câu để Giờ Vàng gợi ý việc hợp với trường hợp của bạn"** (sau bước 6 của B):

- Ô chữ, gợi ý trong ô: "Ví dụ: ai liên lạc với bạn, qua đâu, họ nói gì để bạn chuyển tiền, bạn có cài ứng dụng hay đọc
  mã OTP không".
- Gửi `PUT /cases/{id}/narrative`, rồi thay danh sách việc bằng danh sách B trả về.
- Câu nhắc nhỏ: "Viết rõ việc đã xảy ra, ví dụ "Tôi đã cài ứng dụng họ gửi"." AI chỉ thêm việc về ứng dụng lạ khi lời kể
  nói đã cài.
- Nếu B trả `events`, hiện thu gọn dưới tiêu đề "AI đã làm gì".

Ví dụ cùng một vụ, lời kể giả công an cho thêm "Ngừng trả lời người kia" và "Dừng liên lạc với người tự xưng công an".
Lời kể chuyển nhầm cho thêm "Giữ nguyên khoản tiền lạ đã nhận".

## 9. Hồ sơ

- **Ba nút:**
  - "Đơn trình báo công an" (`statement`).
  - "Đơn đề nghị tra soát gửi Vietcombank" (`trace_request`, mỗi ngân hàng một đơn; tên lấy từ `bank_name`).
  - "Danh mục chứng cứ" (`evidence_index`).
- **Tạo và mở:**
  1. `POST /documents` với `Idempotency-Key` và `{"document_types": [...]}`.
  2. `GET /documents/{id}/content` lấy URL có chữ ký.
  3. Mở PDF trong tab mới hoặc `iframe`. URL hết hạn sau 300 giây thì gọi lại.
- **`is_stale`:** khi là `true`, ghi "Thông tin đã đổi sau khi soạn. Bấm Tạo lại."
- **Thiếu thông tin:** lỗi `422 DOCUMENT_INPUT_INCOMPLETE` thì đọc `error.details[].field` và ghi "Cần xác nhận trước:
  họ tên, số điện thoại, ngân hàng của khoản chuyển".
- **Chỗ chấm:** sau bước 7 của B, đơn theo mẫu thật có chỗ chấm "………" ở thông tin chưa có (ngày sinh, CCCD). Ghi cạnh
  nút: "In ra, viết tay vào chỗ chấm, ký tên. Mang theo căn cước và sao kê khi nộp."
- **Miễn trừ:** `disclaimer` đặt cạnh nút mở.

## 10. Bàn điều tra (P1)

Dùng staff token. Làm tối thiểu ba màn:

1. **Hàng đợi** (`GET /console/cases`): bảng gồm điểm khẩn, thiệt hại, số định danh, có cần duyệt không.
2. **Chi tiết vụ** (`GET /console/cases/{id}`): số tài khoản đã che, dòng thời gian, tiến độ việc.
3. **Cụm và cảnh báo:**
   - Xem cụm: `GET /console/cases/{id}/component`.
   - Bản tóm tắt: `POST .../component/brief`.
   - Tạo, duyệt hoặc từ chối cảnh báo: `/console/risk-flags`.

Không hiện số tài khoản hay số điện thoại đầy đủ ở màn nhân viên.

## 11. Ví mô phỏng (P1)

Ví mô phỏng làm cảnh "người tiếp theo được cảnh báo" trong video.

- **Màn chuyển tiền:** nhập số tài khoản và ngân hàng.
- **Trước khi xác nhận:** frontend gọi Route Handler của Next.js. Route Handler gọi `POST /risk-checks/accounts` với
  `X-API-Key` lấy từ biến môi trường phía server.
- **`decision` là `warn`:** hiện khung đỏ với `message`, `reason_codes` (đổi sang chữ thường), `disclaimer` và đường gửi
  khiếu nại (`appeal_reference`).
- **`decision` là `no_match`:** không hiện gì đặc biệt. Không ghi "an toàn".

## 12. Thông báo lỗi

| Mã | Câu hiện cho người dùng | Làm gì |
|---|---|---|
| `503 MODEL_UNAVAILABLE` | "Chưa đọc được ảnh lúc này. Bạn thử lại sau ít phút; trong lúc chờ, hãy gọi ngân hàng." | Nút "Thử lại" |
| `422 FIELD_VALUE_INVALID` khi đọc ảnh | "Ảnh này không đọc được. Bạn chụp lại rõ hơn hoặc xóa ảnh này." | Nút thử lại hoặc xóa chứng cứ đó |
| `409 IMAGE_LIMIT_REACHED` | "Mỗi vụ tối đa 10 ảnh. Bạn bỏ bớt ảnh trùng hoặc không liên quan." | |
| `413 FILE_TOO_LARGE` | "Ảnh lớn hơn 5 MB. Bạn chụp màn hình thay vì gửi ảnh gốc." | |
| `415 UNSUPPORTED_MEDIA_TYPE` | "Chỉ nhận ảnh PNG hoặc JPG." | |
| `429 RATE_LIMITED` | "Bạn thao tác hơi nhanh, đợi vài giây rồi thử lại." | Chờ theo `Retry-After` |
| `404 CASE_NOT_FOUND` | "Vụ đã hết hạn sau 24 giờ hoặc phiên đã đóng. Bạn tạo vụ mới." | Về màn đầu |
| `409 STALE_RESOURCE` | (không hiện) | Tải lại dữ liệu rồi cho người dùng làm lại |
| `500`, lỗi khác | "Có lỗi, bạn thử lại. Mã: <request_id>" | Ghi `request_id` để B tra |

## 13. Dữ liệu thử và cảnh quay

**Ảnh ca chị Lan:** `agent/eval/images/lan/img-1.png` tới `img-6.png`.

- Ảnh gồm biên lai 3 lần chuyển, một lần nhận lại 260.000đ, sao kê và tin nhắn.
- Sau khi xác nhận đúng, kết quả là: chuyển đi 6.700.000đ, nhận lại 260.000đ, thiệt hại 6.440.000đ. Hai tài khoản nhận ở
  Techcombank và MB.

**Ảnh thật (chỉ có trên máy của A, không đưa vào repo):** bill giả trong bài VOV, chat giả con gái trong bài Tuổi Trẻ.

**Về giờ trong ảnh:** ảnh ca chị Lan ghi ngày 29/11/2026. Chạy với giờ thật, mọi hạn đều "đã quá hạn". Muốn quay cảnh
"còn 18 phút", ngay trước khi quay hãy chuyển một khoản nhỏ thật (ví dụ 10.000đ cho người nhà) rồi chụp biên lai.

**Kịch bản 3 phút:**

| Cảnh | Thời lượng | Nội dung |
|---|---|---|
| 1 | 15 giây | Màn đầu: khung giờ vàng, 4 việc có nguồn |
| 2 | 40 giây | Gửi ảnh, chờ đọc, xem lại: AI tìm đủ giao dịch, bỏ dòng trùng, cảnh báo bill giả |
| 3 | 30 giây | Xác nhận, việc cần làm: đếm ngược, nguồn, kể thêm thì việc đổi theo |
| 4 | 25 giây | Mở đơn trình báo và đơn tra soát PDF |
| 5 | 30 giây | Kiểm tra tin "chuyển nhầm" và tin "lấy lại tiền" |
| 6 | 20 giây (nếu kịp) | Bàn điều tra gom vụ, ví mô phỏng cảnh báo người tiếp theo |

## 14. Kiểm trước khi quay video

- [ ] Màn đầu hiện 4 việc, mỗi việc có dòng nguồn bấm được.
- [ ] Không màn nào hiện chữ tiếng Anh, mã enum hay mã ngân hàng thô.
- [ ] Tiền có dấu chấm và chữ "đ". Giờ là giờ Việt Nam.
- [ ] Gửi 6 ảnh ca chị Lan: chờ không quá 3 phút, không bị ngắt giữa chừng.
- [ ] Xác nhận xong ra thiệt hại 6.440.000đ, không có dòng trùng.
- [ ] Việc cần làm chia nhóm đúng, chỉ nhóm "Làm ngay" có đếm ngược, đánh dấu xong không lỗi.
- [ ] Hai PDF mở được, tiếng Việt có dấu đầy đủ.
- [ ] Kiểm tra tin nhắn ra đúng 4 tin mẫu ở mục 5.
- [ ] Rút mạng hoặc tắt AI: màn đọc ảnh báo lỗi bằng câu thường, màn đầu vẫn dùng được.
- [ ] Mở trên điện thoại thật: chữ đủ to, nút bấm vừa ngón tay.
