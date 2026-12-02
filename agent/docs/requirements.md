# Phần AI Agent: yêu cầu

Nguồn: "Giờ Vàng: đặc tả kỹ thuật" (29/11/2026), mục 1-6. Bản đang có thiếu mục 7-17 và tab Backlog, nên các chỗ phụ thuộc vào đó được ghi thành giả định ở cuối file.

## 1. Phạm vi

Phần agent (người phụ trách: A) là một thư viện Python. Backend (B) gọi vào; giao diện (C) chỉ đọc dữ liệu do backend trả về.

| Tính năng | Phần agent chịu trách nhiệm | Nghiệm thu |
|---|---|---|
| F-02 Tải chứng cứ | Kiểm tra ảnh trùng bằng SHA-256 | Tối đa 10 ảnh, mỗi ảnh ≤ 5 MB (B kiểm tra kích thước) |
| F-03 Đọc và xác nhận trường | Bộ đọc ảnh cách ly: ảnh thành JSON có kiểu, kèm mức chắc chắn và ảnh nguồn. Giá trị sai định dạng chỉ làm rỗng đúng trường đó | Mỗi trường có ảnh gốc bên cạnh, sửa được, phải bấm xác nhận |
| F-04 Hỏi bù | Code liệt kê chỗ thiếu (trường bắt buộc, bộ đọc báo không chắc, mâu thuẫn cùng mã, giờ vô lý); agent chọn hỏi gì và viết lời | Tối đa 3 câu, mỗi câu có lý do |
| F-05 Dòng thời gian và thiệt hại | Bộ đọc nhận ra một giao dịch trên nhiều ảnh; code gộp cùng mã và tính tiền | Đúng 100% trên ca mẫu sau khi người dùng xác nhận |
| F-06 Hồ sơ PDF | Soạn nội dung tường trình và đơn tra soát từ trường đã xác nhận | B dựng PDF |
| F-07 Kế hoạch xử lý | Agent lập kế hoạch theo dữ kiện và lời kể; code bảo đảm 4 việc bắt buộc, tính hạn, lọc số điện thoại và link | Tự cập nhật khi có chứng cứ mới: việc đã xong giữ nguyên, hạn được kéo sớm lại khi cần |
| F-08 Chặn lừa lần hai | Bộ phân loại LLM không công cụ là chính; 4 luật sàn bằng code làm mức sàn và dự phòng | Nhận ra "phí rút tiền", "dịch vụ thu hồi", "hoàn tiền sang tài khoản khác". Tỷ lệ bắt đúng và báo nhầm đo trên bộ giữ lại `eval/messages_holdout.jsonl` |
| F-10 Hàng đợi ưu tiên | Hàm tính điểm khẩn kèm lý do | Xếp theo điểm khẩn |
| F-12 Tóm tắt cụm, soạn đề nghị | Agent soạn, code kiểm tra số liệu | Mọi con số khớp dữ liệu cụm |
| Nghe kể (bổ sung) | Bộ phân tích lời kể cách ly: lời kể thành `NarrativeFacts` (chỉ enum) | Kế hoạch đổi theo lời kể: lộ OTP, cài ứng dụng lạ, còn liên lạc |
| Bộ đánh giá | Bộ tin nhắn, 30 ca, bộ tấn công, 200 vụ | Có số liệu thật để đưa vào README và slide |

Ngoài phạm vi phần agent: F-01 (checklist tĩnh, không gọi AI), dựng PDF, lưu trữ, xác thực, đồ thị (B), giao diện (C).

## 2. Yêu cầu bắt buộc

- R1. Mọi số tiền và thời gian trong hồ sơ do code tính, không do model tính.
- R2. Con số chính thức chỉ dùng giao dịch mà người dùng đã xác nhận chiều, số tiền và "thuộc vụ lừa". Số tài khoản chỉ hiện khi đã xác nhận. Con số tạm tính (dùng cho kế hoạch, điểm khẩn) luôn được ghi rõ là tạm tính.
- R3. Model đọc ảnh và model phân tích lời kể không có công cụ. Model ra quyết định không nhìn thấy chữ thô trong ảnh, trong lời kể hay tin nhắn dán vào.
- R4. Mỗi vụ hỏi tối đa 3 câu. Giới hạn đặt bằng code và đếm theo `CaseState.questions`.
- R5. Agent không có hành động nào ra ngoài hệ thống (không gửi đơn, không gửi tin, không gọi mạng ngoài model).
- R6. Khi model lỗi hoặc hết ngân sách, luồng vẫn chạy: người dùng nhập tay các trường, kế hoạch mặc định và luật F-08 vẫn chạy.
- R7. Không có kết quả viết sẵn cho bất kỳ ca nào. Ảnh lạ của giám khảo phải đi qua đúng luồng thật.
- R8. Có giới hạn chi tiêu trong code: tổng tiền mỗi ngày và số lần gọi model mỗi vụ mỗi ngày (thư viện agent); số lượt mỗi IP (backend).

## 3. Giả định cần nhóm xác nhận

| Mã | Giả định | Ảnh hưởng nếu sai |
|---|---|---|
| G1 | Công thức điểm khẩn tạm (thiếu mục 9): thời gian từ lần chuyển cuối 50 điểm, số tiền 30 điểm, số vụ liên quan 20 điểm | Sửa `tools/urgency.py` |
| G2 | Agent là thư viện trong cùng repo, B gọi trực tiếp, không qua HTTP | Phải thêm một lớp API |
| G3 | Model mặc định là DeepSeek V4.1 Flash trên DeepInfra (Claude trên Bedrock bị chặn với tài khoản nhóm); đã đo trên 21 ca ảnh | Đổi bí danh trong `.env` |
| G4 | Người dùng trả lời câu hỏi bù bằng cách sửa trường, chọn "trùng" hoặc "khác", hoặc tải thêm ảnh. Không gõ chat tự do vào agent | Phải thêm bước làm sạch câu trả lời |
| G5 | Thiệt hại = tổng chuyển đi trừ tổng nhận về của các dòng có vai trò "chuyển cho kẻ lừa" hoặc "lãi mồi", không âm. Màn xác nhận hiện ô "Tính vào thiệt hại" cho từng dòng, **mặc định theo gợi ý của bộ đọc** (dòng lương bộ đọc gắn "không liên quan" thì ô tắt sẵn) | Sửa `tools/money.py` và màn xác nhận |
| G6 | A làm 6 ảnh giả của ca chị Lan, dùng làm dữ liệu test cho bộ đọc | Chậm giai đoạn 2 |
| G7 | Giao dịch chuyển đi cần đủ: số tiền, thời gian, mã giao dịch, tài khoản nhận, ngân hàng nhận, ngân hàng của nạn nhân. Giao dịch nhận về chỉ cần số tiền và thời gian | Sửa `tools/gaps.py` |
| G8 | Danh sách ngân hàng và ví cố định trong `schemas.Bank`. Không có trong danh sách thì người dùng chọn "Khác" | Thêm mã vào `Bank` |
| G9 | Bước "nghe kể" là ô văn bản tùy chọn trên màn tải chứng cứ, không bắt buộc | Đổi giao diện |
