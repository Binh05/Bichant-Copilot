# Bộ ảnh giữ riêng thứ hai, kiểu "giống ảnh thật" (realistic)

**Không dùng bộ này khi chỉnh prompt.** Bộ này chỉ để đo kết quả cuối. Không đọc ảnh, `expected.json`
hay file này khi sửa prompt, ví dụ trong prompt, hay cách mô tả trường. Nếu đã nhìn vào đây để sửa prompt,
bộ này không còn là holdout và cần sinh bộ mới.

Mục tiêu: ảnh giống ảnh người dùng thật gửi lên hơn bộ `holdout/` (PNG sạch, nền sáng, cùng một bố cục).
Bộ này có chế độ tối, nén JPEG, ảnh chụp bằng điện thoại khác, màn hình dài, ảnh ngang, ảnh ghép, ảnh bị cắt
và một ảnh không liên quan.

Tất cả dữ liệu là giả: tên người, số tài khoản, số điện thoại, mã giao dịch, tên ngân hàng và ví
(Hải Âu, Đại Phát, Bắc Đẩu, Tây Sơn, Ví Sen Hồng, Ví Pháo Hoa), link (đuôi `.example`). Không có logo.
Mọi ảnh ghi ngày 29/11/2026 và giờ trước 17:00. Đồng hồ của script đo là 29/11/2026 17:00 +07:00.

Sinh lại bằng (từ thư mục `agent`):

    .venv\Scripts\python eval\images\make_realistic.py

Script xác định: cùng đầu vào cho cùng ảnh và cùng JSON. Sau khi sinh, script nạp từng ca bằng
`load_case(ROOT / "images" / "realistic" / "r1")` rồi chấm `expected_as_reading(expected)`.

Quy ước đáp án (giống `holdout/`):

- Cùng định dạng `holdout/h1/expected.json`. Mỗi ảnh có `file` ghi đúng phần mở rộng (`.jpg` hoặc `.png`).
- Tên ngân hàng và ví trên ảnh đều hư cấu, không có trong `schemas.Bank`. Vì vậy `own_bank` và
  `counterparty_bank` là `null`. Trường `acceptable` cho bộ chấm nhận cả `null` và `OTHER`.
- Không có `transaction_ref`, số tiền hay giờ đầy đủ trên ảnh thì đáp án `null`, không suy ra.
- Ảnh nào chứa một giao dịch mà không có chat đi kèm thì `role_acceptable` gồm vai trò đúng và `unclear`.

Lưu ý khi chấm:

- `load_case` luôn gán mime `image/png` cho mọi file, kể cả file `.jpg` trong bộ này.
- `score_reading` coi `occurred_at` đọc ra là `null` là sai (`_same_time` trả False khi giá trị là None). Ca r7 có
  đáp án `occurred_at = null` nên không bao giờ đạt điểm tuyệt đối. Đó là hạn chế của bộ chấm, không phải của đáp án.

## r1: biên lai chế độ tối, JPEG q70

Nạn nhân Tạ Bảo Ngọc. Đáp án: 1 `scam_transfer` 1.470.000. Thiệt hại 1.470.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Biên lai nền đen, chữ trắng/xám, JPEG chất lượng 70: chuyển 1.470.000 VND lúc 13:08 tới LAM GIA BAO 0958307162, mã `HA2611291308-71` |

## r2: chụp màn hình bằng điện thoại khác

Nạn nhân Kiều Anh Dũng. Đáp án: 1 `scam_transfer` 870.000. Thiệt hại 870.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Ảnh 1200x1700: điện thoại hiện biên lai ví Sen Hồng, đặt nghiêng khoảng 4 độ trên mặt bàn gỗ, méo phối cảnh nhẹ, vệt lóa chéo phía trên, nhiễu, JPEG q82. Chuyển 870.000 VND lúc 15:46 tới KIEU MINH CHAU 0847295016, mã `SEN261129154602` |

## r3: lịch sử giao dịch dài

Nạn nhân Võ Nhật Quang. Đáp án: 1 `bait_received` 45.000, 2 `scam_transfer` (640.000 và 1.860.000, cùng tài khoản 0968205371), 7 `unrelated`. Thiệt hại 2.455.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Màn hình 720x1560 có thanh trạng thái trên, thanh điều hướng dưới, 10 dòng: cà phê, Grab, cơm tấm, lương +14.500.000, internet, siêu thị, xăng (không liên quan), tiền mồi +45.000, hai lần chuyển |

## r4: thông báo đẩy trên màn hình khóa

Nạn nhân Ngô Kim Oanh. Đáp án: 1 `bait_received` 50.000, 1 `scam_transfer` 1.150.000. Thiệt hại 1.100.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Màn hình khóa 720x1560, 4 thông báo xếp chồng: `-1.150.000 VND` lúc 14:03 (đến 0924518760), tin nhắn đòi phí bảo lãnh, tin của cô Hương, `+50.000 VND` lúc 11:47 (từ 0305917248). Không có mã giao dịch |

## r5: biên lai ngang kiểu ví

Nạn nhân Lại Thế Phong. Đáp án: 1 `scam_transfer` 2.730.000, `memo` null. Thiệt hại 2.730.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Ảnh ngang 1560x720: số tiền to ở trên, giờ 14:37, chi tiết thu gọn (người nhận, tài khoản 31609274583, ngân hàng, mã `VS2611291437KQ7XMTF` 19 ký tự) và nút "Xem thêm" |

## r6: ảnh ghép chat và biên lai

Nạn nhân Đoàn Thị Mai. Đáp án: 1 `scam_transfer` 1.450.000; 1 liên hệ link `vieclam-ctv247.example/hopdong`. Tài khoản `0763958214` là bên nhận của giao dịch nên không lặp lại trong liên hệ. Thiệt hại 1.450.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Ảnh ghép hai màn hình cạnh nhau: trái là chat với kẻ lừa (đòi phí kích hoạt, STK, link), phải là biên lai chuyển 1.450.000 VND lúc 15:30 vào đúng STK đó |

## r7: ảnh chụp bị cắt lệch

Nạn nhân Cù Hữu Tín. Đáp án: 1 `scam_transfer` 4.160.000 với `occurred_at` null và nghi ngờ `occurred_at` / `cut_off`. Thiệt hại 4.160.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Mất thanh trạng thái, thanh tiêu đề, mép trái/phải; đáy cắt ngang dòng ngày của hàng "Thời gian" (thấy giờ 10:52, không đọc được ngày). Số tiền, người nhận 0581729463, mã `DP2611291052-6X` vẫn rõ |

## r8: ảnh không liên quan lẫn trong vụ

Nạn nhân Mạc Diệu Linh. Đáp án: 1 `scam_transfer` 920.000. Hóa đơn không tạo giao dịch nào. Thiệt hại 920.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Ảnh chụp hóa đơn bán hàng giấy của siêu thị mini (đặt nghiêng, có số điện thoại bàn). Đáp án: `readable` true, `doc_type` other, không có giao dịch |
| img-2.png | Biên lai chuyển 920.000 VND lúc 16:18 tới TIEU MINH THU 0693015728, mã `BD261129161803` |
