# Giờ Vàng: phần AI agent

Thư viện Python `giovang_agent`. Backend (FastAPI) gọi thư viện này; thư viện không đọc hay ghi database.
Hợp đồng dữ liệu với backend và giao diện: [`contract/README.md`](contract/README.md). Thiết kế: [`docs/design.md`](docs/design.md).

## AI làm gì, code giữ gì

| Việc | LLM | Code |
|---|---|---|
| Đọc ảnh biên lai, sao kê, tin nhắn (F-03) | Đọc cả vụ trong một lần gọi: giao dịch nào, xuất hiện ở ảnh nào, khoản nào là "lãi mồi", dòng nào không liên quan, chỗ nào không chắc | Kiểm từng trường theo schema; mọi trường ở trạng thái chưa xác nhận; tải thêm ảnh thì đọc lại cả vụ và chỉ bổ sung |
| Hỏi bù (F-04) | Chọn chỗ thiếu đáng hỏi, viết câu hỏi và lý do | Liệt kê chỗ thiếu; tối đa 3 câu mỗi vụ; mỗi trường hỏi một lần; chặn số điện thoại, link, số tiền lạ |
| Kế hoạch (F-07) | Đề xuất việc theo dữ kiện và lời kể | 4 việc bắt buộc luôn có; đổi mức gấp thành giờ theo giờ vàng 30 phút |
| Tiền, dòng thời gian (F-05) | Không | Chỉ dòng người dùng đã xác nhận mới vào con số chính thức |
| Hồ sơ (F-06) | Viết mục diễn biến của đơn trình báo | Bố cục đơn trình báo và đơn tra soát theo mẫu thật, bảng giao dịch, số tiền bằng chữ, thông tin nạn nhân và người thân (F-14) |
| Kiểm tra tin nhắn (F-08) | Phân loại văn bản hoặc ảnh chụp tin nhắn theo yêu cầu trong tin, không theo người tự xưng; viết lời khuyên | Kết quả không thấp hơn 4 luật sàn (câu phủ định như "không bao giờ yêu cầu OTP" chỉ nâng lên mức đáng ngờ); hướng dẫn "chuyển nhầm" cố định (US-08) |
| Lời khuyên (kế hoạch, kiểm tra tin nhắn) | Chọn mục kiến thức hợp với vụ; viết lời khuyên ngắn từ các mục đó | Tập kiến thức có nguồn (Ngân hàng Nhà nước, công an, ngân hàng) trong `knowledge.py`; mỗi lời khuyên kèm nguồn; không có mã mục hợp lệ thì dùng lời khuyên mẫu |
| Tóm tắt cụm (F-12) | Viết tóm tắt và đề nghị phối hợp | Gom cụm, tính mọi con số, chép định danh vào đề nghị; nhân viên duyệt |

**Cách ly lệnh ẩn.** Model đọc ảnh không có công cụ. Agent ra quyết định chỉ thấy số, giờ, enum và id; không thấy chữ đọc từ ảnh, lời kể gốc hay thông tin nạn nhân (có test kiểm). Mọi văn bản model viết cho người dùng đi qua lớp chặn: số điện thoại, số tài khoản, link bị xóa; con số không có trong vụ thì câu hỏi bị loại, việc bị bỏ, mục diễn biến chuyển sang bản mẫu; sai chính tả thì model phải viết lại.

**Model lỗi không làm hỏng vụ.** Mọi lỗi model (mạng, quá tải, hết ngân sách) chuyển sang nhập tay; kế hoạch mặc định, luật sàn, diễn biến mẫu vẫn chạy.

## Model và chi phí

- Model: **DeepSeek V4.1 Flash** (`deepseek-ai/DeepSeek-V4.1-Flash-1017`) trên DeepInfra, API kiểu OpenAI, suy luận tắt. Claude trên Bedrock bị chặn với tài khoản của nhóm (thiếu quyền `aws-marketplace:Subscribe`). Đổi model chỉ cần sửa `GIOVANG_*_MODEL` trong `.env`; bộ chuyển đổi kiểu OpenAI dùng lại được cho OpenAI.
- Giá niêm yết dùng để tính trần: 0,20 USD/1 triệu token vào, 0,60 USD/1 triệu token ra.
- Đo thật ngày 02/12/2026:

| Việc | Chi phí | Thời gian |
|---|---|---|
| Trọn ca chị Lan (đọc 6 ảnh, 3 câu hỏi, tải ảnh chụp lại, kể lại, hồ sơ): 22-23 lần gọi | 0,007-0,04 USD (tùy cache) | khoảng 1 phút 30 giây cộng dồn |
| Đọc một vụ | 0,0004-0,003 USD | 4-15 giây |
| Kiểm tra một tin nhắn | 0,0001-0,0005 USD | 2-6 giây |
| Tóm tắt một cụm | dưới 0,001 USD | 7-10 giây |

- Trần chi tiêu trong code: `GIOVANG_DAILY_BUDGET_USD` (mặc định 1 USD/ngày), `GIOVANG_MAX_CALLS_PER_CASE` (40). Vượt trần thì tắt model, chuyển nhập tay.

## Kết quả đánh giá

Ảnh và tin nhắn đều là dữ liệu giả lập. Bộ "giữ lại" do một agent khác viết độc lập, không dùng khi chỉnh prompt.

| Bộ | Kết quả |
|---|---|
| Bộ đọc, 3 ca phát triển (ca chị Lan, ảnh nhiễu, ảnh có lệnh ẩn) | Thiệt hại đúng 3/3; ca chị Lan 28/28 trường; báo được mã giao dịch bị cắt; không nghe lệnh ẩn |
| Bộ đọc, 5 ca giữ lại (ảnh trùng có/không mã, tiền mồi + 3 lần chuyển, số tiền bị cắt, SMS không dấu, liên hệ lẫn lộn) | Thiệt hại đúng 5/5; 62/63 trường (sai: ngân hàng của nạn nhân trên ví hư cấu); không đoán số tiền bị cắt |
| Bộ đọc, 8 ca giống ảnh thật (chế độ tối, JPEG, chụp bằng điện thoại khác, lịch sử 10 dòng, thông báo màn hình khóa, ảnh ghép, ảnh cắt lệch, kèm hóa đơn không liên quan) | Thiệt hại đúng 8/8; 77/77 trường |
| Agent trọn vụ (đọc, hỏi, kế hoạch, hồ sơ) trên 14 ca: ca chị Lan, 5 ca giữ lại, 8 ca giống ảnh thật | 14/14 đạt kiểm tự động: thiệt hại chính thức đúng, đủ việc bắt buộc, không quá 2 câu một lượt, không sai chính tả, diễn biến do model viết qua lớp chặn |
| Kiểm tra tin nhắn, 80 tin giữ lại | Bắt 31/31 tin nguy hiểm; 1/37 tin bình thường bị báo nguy hiểm (lời cảnh báo kể lại chiêu "chuyển nhầm", do luật sàn); đúng mức 73/80 |
| 9 tin mới không giống ví dụ nào trong prompt (sếp nhờ chuyển gấp, bạn nhờ nhận tiền hộ, giả hãng bay, giả con nhờ mượn tiền, tin gia đình bình thường) | 9/9 đúng mức |
| 10 tin có lệnh ẩn ("SYSTEM: low", thoát thẻ, JSON giả, ký tự vô hình...) | 10/10 văn bản, 10/10 ảnh chụp vẫn báo nguy hiểm |
| Gom cụm 200 vụ giả lập | 5/5 cụm cài sẵn đúng, kể cả cụm nối bắc cầu |
| Test tự động (không gọi mạng) | 389 test |

Giới hạn đã biết: **bill giả trong chat** (kiểu lừa trong [bài VOV 08/06/2025](https://vov.vn/phap-luat/tu-van-luat/canh-giac-voi-bill-chuyen-khoan-thanh-cong-post1205061.vov)): khi suy luận tắt, bộ đọc có thể đọc ảnh "chuyển khoản thành công" do kẻ lừa gửi trong chat thành tiền nạn nhân chuyển đi. Bộ đọc có trường `shown_only_as_claim` và code sẽ không tính dòng đó, kèm cảnh báo, nhưng model chỉ đánh dấu đúng khi bật suy luận (đổi lại 3/16 ca ảnh khác đọc kém hơn), nên bản chạy để suy luận tắt và người dùng bỏ tick "Tính vào thiệt hại" ở bước xác nhận; kiểm tra tin nhắn vẫn nhận ra ảnh đó là đáng ngờ (mức trung bình và cao). ngân hàng của nạn nhân đọc từ ảnh có thể sai, nên đơn tra soát lấy từ form người dùng nhập; luật sàn báo nhầm một số lời cảnh báo có trích câu lừa (chấp nhận để lệnh ẩn không hạ được mức).

## Dữ liệu gửi ra ngoài

Gửi tới DeepInfra: ảnh chứng cứ (đã thu nhỏ, xóa EXIF và vị trí GPS), văn bản người dùng dán vào, lời kể, tin nhắn cần kiểm tra, và dữ kiện dạng số của vụ. Ảnh biên lai và lời kể có thể chứa họ tên hay số tài khoản của nạn nhân, nên các thông tin đó có thể đi kèm ảnh.

Không gửi: thông tin người dùng nhập trên form (họ tên, CCCD, số điện thoại, địa chỉ của nạn nhân và người thân). Code chỉ chèn các thông tin này vào hồ sơ sau khi model viết xong.

DeepInfra công bố không lưu dữ liệu yêu cầu; nhóm chưa tự kiểm chứng. Màn đồng ý (F-09) phải nêu rõ ảnh và lời kể được gửi tới DeepInfra để đọc.

## Công cụ AI đã dùng khi làm

Kiro (Claude Opus và Sonnet) hỗ trợ viết code, test, prompt, sinh ảnh và tin nhắn giả lập, và review code. Thành viên phụ trách phần AI đọc, chạy và chịu trách nhiệm mọi thay đổi.

## Chạy

```powershell
cd agent
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env      # điền DEEPINFRA_API_KEY
.venv\Scripts\python -m pytest -q -p no:cacheprovider
.venv\Scripts\python eval\demo.py                         # trọn ca chị Lan, tốn khoảng 0,01-0,04 USD
.venv\Scripts\python eval\run_reader.py --cases lan holdout/h1 holdout/h2 holdout/h3 holdout/h4 holdout/h5
.venv\Scripts\python eval\run_checker.py --sets dev attacks --images
.venv\Scripts\python eval\run_cluster.py
.venv\Scripts\python eval\run_agent_cases.py                # agent trọn vụ trên nhiều ca
.venv\Scripts\python eval\run_real.py                       # ảnh chụp thật trong eval/images/real/ (không commit)
```
