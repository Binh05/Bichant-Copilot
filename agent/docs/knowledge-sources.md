# Tập kiến thức cho lời khuyên

Mọi lời khuyên Giờ Vàng đưa cho người dùng đều lấy từ `src/giovang_agent/knowledge.py`. Mỗi mục có mã (ví dụ
`K-06`), câu khuyên và nguồn.

- **Kế hoạch:** model chỉ CHỌN mục nào áp dụng cho vụ (theo dữ kiện và lời kể) và mức gấp. Câu chữ và nguồn do code
  lấy từ mục. Mã lạ, hoặc mục không dành cho kế hoạch, bị bỏ.
- **Kiểm tra tin nhắn:** model tự đánh giá mức rủi ro. Lời khuyên viết dựa trên các mục có trong prompt và phải trả
  mã mục đã dùng (`advice_ids`). Không có mã hợp lệ thì code dùng lời khuyên mẫu, cũng có nguồn.
- **Hướng dẫn "chuyển nhầm":** câu chữ cố định theo cảnh báo của Công an TP Hà Nội (29/11/2026).
- `PlanItem.sources` và `ScamVerdict.sources` mang nguồn để C hiện "Nguồn: ..." kèm link.

Không có số điện thoại nào trong tập: chỉ khuyên "số tổng đài in trên thẻ hoặc trong ứng dụng ngân hàng", vì kẻ
lừa từng dùng số dạng 1900 giả tổng đài.

## Trạng thái kiểm nguồn

Bản nháp gốc: `momo/drafts/knowledge.md` (soạn 01/12/2026). Ngày 02/12/2026 Kiro đã mở từng link và đối chiếu: nội
dung các mục khớp với bài. **Người trong nhóm cần đọc lại trước khi đưa cho giám khảo**, rồi sửa `STATUS` trong
`knowledge.py`.

| Mục | Nội dung | Nguồn | Đối chiếu |
|---|---|---|---|
| K-01 | Báo ngân hàng ngay, nói rõ thủ đoạn, thời điểm, giao dịch lạ | Ngân hàng Nhà nước (Vụ Thanh toán), diễn đàn 01/12/2026; Công đoàn Ngân hàng | Khớp |
| K-02 | Tạm ngừng ngân hàng điện tử, ra chi nhánh | Ngân hàng Nhà nước | Khớp |
| K-03 | Trình báo công an, cung cấp thông tin kẻ lừa | Ngân hàng Nhà nước; Công đoàn Ngân hàng | Khớp |
| K-04 | Giữ tin nhắn, số tài khoản nhận, biên lai, số điện thoại | Công đoàn Ngân hàng; Công an Hà Nội | Khớp |
| K-05 | Ngân hàng không hỏi OTP, mật khẩu; không bấm link, không quét QR lạ | Vietcombank 21/05/2025; Công an Thái Nguyên | Khớp |
| K-06 | Cài ứng dụng lạ, mất máy: khóa tài khoản VNeID, báo ngân hàng | Công an Thái Nguyên (Nghị định 69/2024, sửa bởi 320/2026) | Khớp. Bài có số tổng đài VNeID; không dùng |
| K-10 | Ứng dụng ngân hàng cảnh báo tài khoản rủi ro thì không chuyển | Ngân hàng Nhà nước; VOV 08/06/2025 | Khớp |
| K-21 | Nhận tiền lạ: giữ nguyên, tự liên hệ ngân hàng, không chuyển sang tài khoản khác (kể cả cớ VNeID) | Công an TP Hà Nội 29/11/2026 (qua Báo Tin tức, Báo Văn hóa) | Khớp |
| K-22 | Trả tiền "chuyển nhầm" rồi bị đòi "lãi" như khoản vay | Cục Cảnh sát hình sự, Bộ Công an (VnExpress International) | Khớp |
| K-30 | Dịch vụ hứa lấy lại tiền là bẫy lừa lần hai | Công đoàn Ngân hàng; Bộ Công an (qua Báo Văn hóa) | Khớp. Chưa tìm được cảnh báo riêng về "luật sư, hacker" |
| K-31 | Bị đòi chuyển tiền trước để nhận việc, rút tiền: dừng lại | Chuyên gia Dự án Chống lừa đảo (Tiền Phong); Bộ Công an | Khớp |
| K-32 | Dừng lại, xác minh qua kênh độc lập, rồi mới làm | Chuyên gia Dự án Chống lừa đảo (Tiền Phong) | Khớp |
| K-40 | Các thủ đoạn chính (giả cơ quan, giả người thân bằng AI, giả người bán) | Cục Cảnh sát hình sự, Bộ Công an | Khớp |
| K-41 | Giả nhân viên ngân hàng mời mở thẻ, xin OTP, đòi phí | Vietcombank | Khớp |
| K-50 | Ảnh chuyển khoản thành công có thể giả; chỉ tin khi tiền vào tài khoản | Cơ quan công an, theo VOV 08/06/2025 | Khớp (mục mới, không có trong bản nháp) |
| K-51 | Trình báo ở công an xã, phường, hoặc qua mục Kiến nghị phản ánh trên VNeID | Cơ quan công an, theo VOV 08/06/2025 | Khớp (mục mới) |

Không đưa vào: K-07 (nói với người thân: chưa có điều kiện rõ trong dữ kiện của vụ), K-24 (điều luật: đơn và lời
khuyên không trích luật), mục F (số tổng đài), mục G (số liệu cho slide).

## Còn thiếu nguồn

Tìm ngày 02/12/2026, chưa ra:

1. **"30 phút giờ vàng"** (bài Tuổi Trẻ về Công an TP.HCM mà đặc tả trích). Giao diện đã đổi câu thành "Báo ngân hàng
   càng sớm càng dễ giữ lại tiền". Hạn 30 phút trong kế hoạch vẫn là quy tắc của sản phẩm, không ghi là khuyến cáo
   của cơ quan nào. Có bài gốc thì thêm vào và có thể nói lại "30 phút".
2. **Công an không làm việc qua điện thoại, không yêu cầu chuyển tiền vào "tài khoản an toàn"**: chưa có bài chính
   thức tiếng Việt. K-40 chỉ mô tả thủ đoạn.
3. **Kênh "Báo cáo lừa đảo" trong ứng dụng MoMo**: chưa tìm được trang chính thức của MoMo.
4. **Giấy tờ cần mang khi trình báo**: việc bắt buộc ghi "đơn trình báo, ảnh chứng cứ và CCCD" theo lẽ thường, chưa có
   nguồn.
5. Thay link vietnam.vn (trang dịch lại) bằng link bài gốc tiếng Việt.
