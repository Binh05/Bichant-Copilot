# Tập kiến thức cho lời khuyên

Mọi lời khuyên Giờ Vàng đưa cho người dùng đều lấy từ `src/giovang_agent/knowledge.py`. Mỗi mục có mã (ví dụ
`K-06`), câu khuyên và nguồn.

- **Kế hoạch:** model chỉ CHỌN mục nào áp dụng cho vụ (theo dữ kiện và lời kể) và mức gấp. Câu chữ và nguồn do code
  lấy từ mục. Mã lạ, hoặc mục không dành cho kế hoạch, bị bỏ. Mục dài có câu ngắn riêng cho kế hoạch
  (`PLAN_TEXT`, tối đa 35 chữ, cùng ý và cùng nguồn) để mỗi việc trên màn hình chỉ vài câu.
- **Kiểm tra tin nhắn:** model tự đánh giá mức rủi ro. Lời khuyên viết dựa trên các mục có trong prompt và phải trả
  mã mục đã dùng (`advice_ids`). Không có mã hợp lệ thì code dùng lời khuyên mẫu, cũng có nguồn.
- **Hướng dẫn "chuyển nhầm":** câu chữ cố định theo cảnh báo của Công an TP Hà Nội (29/11/2026).
- `PlanItem.sources` và `ScamVerdict.sources` mang nguồn để C hiện "Nguồn: ..." kèm link.

Không có số điện thoại nào trong tập: chỉ khuyên "số tổng đài in trên thẻ hoặc trong ứng dụng ngân hàng", vì kẻ
lừa từng dùng số dạng 1900 giả tổng đài.

## Trạng thái kiểm nguồn

Nguồn: bản nháp `momo/drafts/knowledge.md` (01/12/2026) và 17 link nhóm tìm thêm ngày 02/12/2026. Kiro đã mở từng
link và đối chiếu: nội dung các mục khớp với bài. **Người trong nhóm cần đọc lại trước khi đưa cho giám khảo**, rồi
sửa `STATUS` trong `knowledge.py`.

| Mục | Nội dung | Nguồn | Dùng ở |
|---|---|---|---|
| K-01 | Báo ngân hàng ngay, nói rõ thủ đoạn, thời điểm, giao dịch lạ | Ngân hàng Nhà nước (Báo Công đoàn Việt Nam, 01/12/2026); Công đoàn Ngân hàng | Việc bắt buộc, tin nhắn |
| K-02 | Tạm ngừng ngân hàng điện tử, ra chi nhánh | Ngân hàng Nhà nước | Kế hoạch |
| K-03 | Trình báo công an, cung cấp thông tin kẻ lừa | Ngân hàng Nhà nước; Công đoàn Ngân hàng | Việc bắt buộc |
| K-04 | Giữ tin nhắn, số tài khoản nhận, biên lai, số điện thoại | Công đoàn Ngân hàng; Công an Hà Nội | Việc bắt buộc |
| K-05 | Không đưa OTP, mật khẩu; "3 không": không bấm link lạ, không quét mã lạ, không cài ứng dụng lạ | Công an TP.HCM (Tuổi Trẻ); Vietcombank; Công an Thái Nguyên | Tin nhắn |
| K-06 | Cài ứng dụng lạ, mất máy: khóa tài khoản VNeID, báo ngân hàng | Công an Thái Nguyên (Khoa học và Đời sống) | Kế hoạch, tin nhắn |
| K-07 | Nói ngay với người thân, đừng âm thầm chịu đựng | Hiệu trưởng ĐH Ngân hàng TP.HCM (Tiền Phong); Bộ Công an (Thanh tra) | Tin nhắn |
| K-10 | Ứng dụng ngân hàng, ví cảnh báo tài khoản rủi ro thì dừng, không chuyển | Ngân hàng Nhà nước; MoMo ("Kiểm trước tin sau", VnExpress 31/07/2026) | Tin nhắn |
| K-21 | Nhận tiền lạ: giữ nguyên, tự liên hệ ngân hàng, không chuyển sang tài khoản khác (kể cả cớ VNeID) | Công an TP Hà Nội (Báo Văn hóa, 30/11/2026) | Kế hoạch, tin nhắn, hướng dẫn "chuyển nhầm" |
| K-22 | Trả tiền "chuyển nhầm" rồi bị đòi "lãi" như khoản vay | Cục Cảnh sát hình sự, Bộ Công an (VnExpress International) | Kế hoạch, tin nhắn |
| K-30 | Chỉ ngân hàng và công an được phong tỏa; "dịch vụ thu hồi tiền" là lừa lần hai | Kinh tế Chứng khoán; Công đoàn Ngân hàng; Công an Hà Nội | Kế hoạch (lừa việc làm, đầu tư, tình cảm, "lấy lại tiền"), tin nhắn |
| K-31 | Bị đòi chuyển tiền trước để nhận việc, rút tiền: dừng lại | Dự án Chống lừa đảo (Tiền Phong); Bộ Công an | Việc bắt buộc, tin nhắn |
| K-32 | Tin nhờ chuyển, vay tiền kể cả từ người quen: gọi trực tiếp bằng số đã lưu để kiểm tra; dừng lại, kiểm chứng, rồi mới làm | Bộ Công an (Thanh tra); Dự án Chống lừa đảo (Tiền Phong) | Kế hoạch, tin nhắn |
| K-40 | Các thủ đoạn phổ biến | Công an TP.HCM (Tuổi Trẻ); Cục Cảnh sát hình sự | Tin nhắn |
| K-41 | Giả nhân viên ngân hàng mời mở thẻ, xin OTP, đòi phí | Vietcombank | Tin nhắn |
| K-42 | Công an không làm việc qua điện thoại, mạng xã hội; không chuyển tiền để "xác minh" | Bộ Công an (Thanh tra); Công an phường Buôn Ma Thuột (Kiến Thức) | Kế hoạch (giả công an), tin nhắn |
| K-50 | Ảnh chuyển khoản thành công có thể giả; chỉ tin khi tiền vào tài khoản | Cơ quan công an (VOV, 08/06/2025) | Việc "kiểm tra số dư", tin nhắn |
| K-51 | Trình báo ở công an xã, phường, hoặc qua mục Kiến nghị phản ánh trên VNeID | Cơ quan công an (VOV); Bộ Công an (Thanh tra) | Việc bắt buộc |
| K-52 | Mang căn cước, sao kê, bằng chứng khi trình báo | Kinh tế Chứng khoán | Việc bắt buộc |
| K-60 | 30 phút đầu là "khung giờ vàng": khóa thẻ, đổi mật khẩu, gỡ ứng dụng, báo công an | Thượng tá Nguyễn Thị Việt Hà, Công an TP.HCM (Tuổi Trẻ, 09/10/2026) | Màn đầu, việc gọi ngân hàng, tin nhắn |
| K-61 | Đổi mật khẩu ngân hàng và ví | Công an TP.HCM; Công an Thái Nguyên | Kế hoạch |
| K-62 | Gỡ ứng dụng lạ đã cài | Công an TP.HCM; Công an Thái Nguyên | Kế hoạch |
| K-63 | Báo cáo lừa đảo trong ứng dụng MoMo (2 bước, ẩn danh) | MoMo (trang Báo cáo lừa đảo); VnExpress | Kế hoạch (khi có giao dịch qua MoMo), tin nhắn |

Không đưa vào: điều luật (đơn và lời khuyên không trích luật), số tổng đài, số liệu cho slide.

## Link nhóm gửi mà không dùng

- `accgroup.vn`, `fingo.vn`: trang dịch vụ luật và blog tài chính, không phải cơ quan hay báo.
- `thuvienphapluat.vn`: chặn truy cập tự động (HTTP 403), không đối chiếu được.
- `momo.vn/hoi-dap/...lay-cap-tai-khoan...`: trang chỉ có địa chỉ và số tổng đài; tập không dùng số điện thoại.
- `baolaocai.vn/...chuyen-khoan-nham...`: trang không trả nội dung bài; đã có bản của Báo Văn hóa cùng nội dung.
- `eva.vn/...vneid...chuyen-tien-nham`: cùng nội dung với Báo Văn hóa; giữ Báo Văn hóa vì là báo chính thống hơn.

## Còn thiếu

- Ngày đăng của bài Báo Thanh tra, Kiến Thức, Kinh tế Chứng khoán và Khoa học và Đời sống: trang không ghi rõ.
- Bài gốc tiếng Việt của Công đoàn Ngân hàng (K-01, K-03, K-04) và của Cục Cảnh sát hình sự (K-22, K-40): đang dùng
  vietnam.vn và VnExpress International.
