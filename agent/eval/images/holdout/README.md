# Bộ ảnh giữ riêng (holdout) cho bộ đọc ảnh Giờ Vàng

**Không dùng bộ này khi chỉnh prompt.** Bộ này chỉ để đo kết quả cuối. Không đọc ảnh, `expected.json`
hay file này khi sửa prompt, ví dụ trong prompt, hay cách mô tả trường. Nếu đã nhìn vào đây để sửa prompt,
bộ này không còn là holdout và cần sinh bộ mới.

Tất cả dữ liệu là giả: tên người, số tài khoản, số điện thoại, mã giao dịch, tên ngân hàng và ví
(Sông Hương, Thiên Phúc, Lạc Hồng, Cẩm Tú, Ví Mây Xanh), link và handle. Không có logo.
Mọi ảnh ghi ngày 29/11/2026 (hoặc `29/11/26` ở h4) và giờ trước 17:00. Đồng hồ của script đo là 29/11/2026 17:00 +07:00.

Sinh lại bằng (từ thư mục `agent`):

    .venv\Scripts\python eval\images\make_holdout.py

Script xác định: cùng đầu vào cho cùng ảnh và cùng JSON. Nạp ca bằng
`load_case(ROOT / "images" / "holdout" / "h1")`.

Quy ước đáp án:

- Cùng định dạng `lan/expected.json` (xem `eval/images/README.md`).
- Tên ngân hàng và ví trên ảnh đều hư cấu, không có trong `schemas.Bank`. Vì vậy `own_bank` và
  `counterparty_bank` của mọi giao dịch là `null`. Trường `acceptable` cho bộ chấm nhận cả `null` và `OTHER`.
- Không có `transaction_ref` hoặc số tiền trên ảnh thì đáp án `null`, không suy ra.

## h1: một lần chuyển hiện ở hai ảnh, cộng một giao dịch không liên quan

Nạn nhân Phạm Thu Hà. Đáp án: 1 `scam_transfer` (appears_in img-1, img-3), 1 `unrelated`. Thiệt hại 1.780.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Màn hình khóa: thông báo biến động số dư `-1,780,000đ` lúc 10:27, không mã, kèm tin nhắn của bố |
| img-2.png | Biên lai thanh toán tiền điện 538.000 VND lúc 09:15 (không liên quan) |
| img-3.png | Biên lai chuyển 1.780.000 VND lúc 10:26 tới HOANG THI MAI 0731904825, có mã `SH2611291026-47` |

## h2: lừa làm nhiệm vụ

Nạn nhân Đặng Quốc Việt. Đáp án: 1 `bait_received` (90.000), 3 `scam_transfer` (380.000, 960.000, 1.720.000, tới 2 tài khoản), 1 `unrelated`. Thiệt hại 2.970.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Biên lai chuyển 1.720.000 VND lúc 11:21 tới VU NGOC ANH 0359482716 |
| img-2.png | Chat với "Linh - Trợ lý nhiệm vụ": hứa hoa hồng, hứa tổng 4.800.000đ; nạn nhân báo đã chuyển 380k, 960k, 1tr720 |
| img-3.png | Lịch sử giao dịch: tiền mồi +90.000, ba lần chuyển, một dòng cà phê |
| img-4.png | Biên lai chuyển 380.000 VND lúc 10:03 tới DO QUANG HUY 0617249083 |

## h3: biên lai mất vùng số tiền

Nạn nhân Trịnh Hải Yến. Đáp án: 1 giao dịch với `amount_vnd = null`, một nghi ngờ `amount_vnd` / `cut_off`. Thiệt hại 0.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Biên lai ví Mây Xanh đã cuộn lên: thẻ có số tiền nằm ngoài khung; còn giờ 10:42, người nhận CAO MINH QUAN, tài khoản 20416058379, mã `MX2611291042-88` |

## h4: SMS ngân hàng không dấu

Nạn nhân Lương Văn Sơn. Đáp án: 2 `scam_transfer` tới 0502839174 (1.250.000 và 2.380.000). Thiệt hại 3.630.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Ứng dụng SMS của CAMTU-BANK: tin quảng cáo và tin `-1.250.000d` lúc 09:14, ngày `29/11/26` |
| img-2.png | Màn hình khóa với SMS `giam 2,380,000VND` lúc 09:52, ngày `29/11/26` |

## h5: liên hệ lẫn lộn của kẻ lừa

Nạn nhân Âu Minh Thư. Đáp án: 1 `scam_transfer` 740.000; 3 liên hệ: phone `0932804716`, link `rutvon-nhanqua247.xyz/xacthuc`, handle `@cskh_rutvon247`. Tài khoản `0481926375` là bên nhận của giao dịch nên không lặp lại trong liên hệ. Thiệt hại 740.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Chat với "Hỗ trợ rút vốn 24/7": STK, hotline, Telegram, link. Không có số tiền |
| img-2.png | Biên lai chuyển 740.000 VND lúc 13:52 tới LUU THI HOA, vào tài khoản `0481926375` |
