# Phần AI Agent: yêu cầu

Nguồn: "Giờ Vàng: đặc tả kỹ thuật" (29/11/2026), mục 1-6. Bản đang có thiếu mục 7-17 và tab Backlog, nên các chỗ phụ thuộc vào đó được ghi thành giả định ở cuối file.

## 1. Phạm vi

Phần agent (người phụ trách: A) là một thư viện Python. Backend (B) gọi vào; giao diện (C) chỉ đọc dữ liệu do backend trả về.

| Tính năng | Phần agent chịu trách nhiệm | Nghiệm thu (từ đặc tả) |
|---|---|---|
| F-02 Tải chứng cứ | Kiểm tra ảnh trùng bằng SHA-256 | Tối đa 10 ảnh, mỗi ảnh ≤ 5 MB (B kiểm tra kích thước) |
| F-03 Đọc và xác nhận trường | Bộ đọc ảnh cách ly: ảnh thành JSON có kiểu, kèm mức chắc chắn và ảnh nguồn | Mỗi trường có ảnh gốc bên cạnh, sửa được, phải bấm xác nhận |
| F-04 Hỏi bù | Code tìm trường thiếu, mâu thuẫn, trùng; agent diễn đạt câu hỏi | Tối đa 3 câu, mỗi câu có lý do |
| F-05 Dòng thời gian và thiệt hại | Code tính tiền và sắp thứ tự | Đúng 100% trên ca mẫu |
| F-06 Hồ sơ PDF | Soạn nội dung tường trình và đơn tra soát từ trường đã xác nhận | B dựng PDF |
| F-07 Kế hoạch xử lý | Việc cần làm theo tình huống, có hạn | Tự cập nhật khi có chứng cứ mới |
| F-08 Chặn lừa lần hai | Luật bằng code và bộ phân loại model không công cụ | Nhận ra "phí rút tiền", "dịch vụ thu hồi", "hoàn tiền sang tài khoản khác" |
| F-10 Hàng đợi ưu tiên | Hàm tính điểm khẩn kèm lý do | Xếp theo điểm khẩn |
| F-12 Tóm tắt cụm, soạn đề nghị | Agent soạn, code kiểm tra số liệu | Mọi con số khớp dữ liệu cụm |
| Bộ đánh giá | 30 ca, bộ tấn công, 200 vụ | Có số liệu thật để đưa vào README và slide |

Ngoài phạm vi phần agent: F-01 (checklist tĩnh, không gọi AI), dựng PDF, lưu trữ, xác thực, đồ thị (B), giao diện (C).

## 2. Yêu cầu bắt buộc

- R1. Mọi số tiền và thời gian trong hồ sơ do code tính, không do model tính.
- R2. Chỉ trường người dùng đã xác nhận mới được vào hồ sơ và vào phép tính thiệt hại chính thức.
- R3. Model đọc ảnh không có công cụ. Model ra quyết định không nhìn thấy chữ thô trong ảnh hay tin nhắn dán vào.
- R4. Mỗi vụ hỏi tối đa 3 câu. Giới hạn đặt bằng code.
- R5. Agent không có hành động nào ra ngoài hệ thống (không gửi đơn, không gửi tin, không gọi mạng ngoài model).
- R6. Khi model lỗi hoặc hết ngân sách, luồng vẫn chạy: người dùng nhập tay các trường, luật F-08 vẫn chạy.
- R7. Không có kết quả viết sẵn cho bất kỳ ca nào. Ảnh lạ của giám khảo phải đi qua đúng luồng thật.
- R8. Có giới hạn chi tiêu trong code: tổng tiền mỗi ngày, số lần gọi model mỗi vụ và mỗi IP.

## 3. Giả định cần nhóm xác nhận

| Mã | Giả định | Ảnh hưởng nếu sai |
|---|---|---|
| G1 | Công thức điểm khẩn tạm (thiếu mục 9): thời gian từ lần chuyển cuối 50 điểm, số tiền 30 điểm, số vụ liên quan 20 điểm | Sửa `tools/urgency.py` |
| G2 | Agent là thư viện trong cùng repo, B gọi trực tiếp, không qua HTTP | Phải thêm một lớp API |
| G3 | Model mặc định là Claude Haiku 5.5 trên Bedrock; chốt sau buổi thử 8 ảnh | Đổi model ID trong adapter |
| G4 | Người dùng trả lời câu hỏi bù bằng cách sửa trường hoặc tải thêm ảnh, không gõ chat tự do vào agent | Phải thêm bước làm sạch câu trả lời |
| G5 | Thiệt hại = tổng tiền chuyển đi trừ tổng tiền nhận lại, không âm | Sửa `tools/money.py` |
| G6 | A làm 6 ảnh giả của ca chị Lan, dùng làm dữ liệu test cho bộ đọc | Chậm giai đoạn 2 |
| G7 | Giao dịch chuyển đi cần đủ: số tiền, thời gian, mã giao dịch, tài khoản nhận, ngân hàng nhận, ngân hàng của nạn nhân. Giao dịch nhận về chỉ cần số tiền và thời gian | Sửa `tools/gaps.py` |
