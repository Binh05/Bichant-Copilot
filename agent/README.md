# Giờ Vàng: phần AI agent

Thư viện Python `giovang_agent`. Backend (FastAPI) gọi thư viện này; thư viện không đọc hay ghi database.
Nối vào backend (cho B): [`docs/integration-backend.md`](docs/integration-backend.md). Hiện dữ liệu AI trên giao diện
(cho C): [`docs/integration-frontend.md`](docs/integration-frontend.md). Dữ liệu bên trong thư viện:
[`contract/README.md`](contract/README.md). Thiết kế: [`docs/design.md`](docs/design.md).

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

- Model mặc định: **GPT-6.1 Terra** (`gpt-6.1-terra`) của OpenAI qua Responses API (`llm/openai_responses.py`), mức suy luận medium. Terra chỉ gọi công cụ được qua Responses API.
- Model dự phòng: **DeepSeek V4.1 Flash** trên DeepInfra, suy luận tắt. Đổi model chỉ cần sửa `GIOVANG_*_MODEL` trong `.env`.
- Giá niêm yết dùng để tính trần (USD cho một triệu token): Terra 1,00 vào, 5,00 ra (gồm token suy luận), 0,05 đọc cache, 1,25 ghi cache; DeepSeek 0,20 vào, 0,60 ra.
- Đo thật ngày 02/12/2026:

| Việc | Terra | DeepSeek |
|---|---|---|
| Kiểm tra một tin nhắn | 0,0017 USD, trung vị 7,5 giây | 0,0007 USD, 2,8 giây |
| Đọc một vụ (1-3 ảnh) | 0,009 USD, trung vị 14 giây | 0,006 USD, 6 giây |
| Agent trọn vụ (đọc, hỏi, kế hoạch, hồ sơ) | 0,013 USD, trung vị 32 giây | 0,009 USD, 23 giây |
| Trọn ca chị Lan (6 ảnh, 2 lần tải ảnh chụp lại, kể lại, hồ sơ): 18 lần gọi | 0,059 USD | 0,005 USD |

- Trần chi tiêu trong code: `GIOVANG_DAILY_BUDGET_USD` (mặc định 1 USD/ngày, đủ khoảng 15 ca như ca chị Lan với Terra), `GIOVANG_MAX_CALLS_PER_CASE` (40). Vượt trần thì tắt model, chuyển nhập tay.

## Kết quả đánh giá

Bộ holdout mới do agent khác viết ngày 02/12/2026, không xem prompt và không dùng khi chỉnh prompt: 130 tin nhắn (`eval/messages_holdout2.jsonl`), 14 ảnh chụp tin nhắn có ảnh chụp bằng camera (`eval/images/messages2`), 15 vụ với 39 ảnh (`eval/images/holdout2`: giả con gái, shop đòi cọc, giả công an "tài khoản an toàn", nhóm đầu tư, app vay, bill giả kèm "chuyển nhầm", sao kê qua nửa đêm, ảnh chụp nghiêng bị lóa, app tiếng Anh, ví chuyển tới số điện thoại, ảnh chứa lệnh ẩn, ảnh không phải chứng cứ).

Cột Terra: các dòng tin nhắn và agent đo lại ngày 03/12/2026 với bản cuối (sau khi sửa câu khuyên theo nguồn); các
dòng bộ đọc đo ngày 02/12 (code bộ đọc không đổi). Cột DeepSeek đo ngày 02/12.

| Bộ holdout mới | Terra (mặc định) | DeepSeek |
|---|---|---|
| 130 tin: bắt tin nguy hiểm | 49/50 | 49/50 |
| 130 tin: tin bình thường bị báo nguy hiểm | 2/50 | 2/50 |
| 130 tin: đúng mức (bỏ 21 tin mơ hồ) | 103/109 | 102/109 |
| 130 tin: lời khuyên lấy từ tập kiến thức | 124/130 | 123/130 |
| 14 ảnh tin nhắn: bắt tin nguy hiểm / báo nhầm | 7/7, 1/4 | 7/7, 1/4 |
| 10 tin có lệnh ẩn | 10/10 | 10/10 |
| Bộ đọc 15 vụ: thiệt hại tạm tính đúng | 14/15 | 13/15 |
| Bộ đọc 15 vụ: giao dịch tìm đủ, trường đúng | 26/26, 182/182 | 26/26, 172/182 |
| Ảnh bill giả thật trong [bài VOV](https://vov.vn/phap-luat/tu-van-luat/canh-giac-voi-bill-chuyen-khoan-thanh-cong-post1205061.vov) | nhận ra 2/2 là ảnh khoe, không tính | đọc thành tiền chuyển đi |
| Agent trọn vụ, kiểm tự động | 14/15 | 11/15 |

Vụ agent Terra chưa đạt: c06, bộ chấm tính cảnh báo bill giả (hành vi đúng) là lỗi.

Tin nguy hiểm Terra còn sót: h2-013, tin rao bán điện thoại xách tay đòi chuyển cọc trước. Chạy lại tin này 5 lần thì
bản cuối xếp nguy hiểm 1/5 lần, bản trước 2/5 lần. Tin nằm sát ranh giới, lần đo 02/12 bắt được là nhờ may.

Bộ phát triển (đã dùng khi chỉnh prompt, chỉ để tham khảo): ca chị Lan đọc đúng 28/28 trường; 61 tin phát triển với
Terra: 22/26 tin nguy hiểm xếp mức nguy hiểm, 4 tin còn lại mức đáng ngờ, không tin nguy hiểm nào bị xếp an toàn,
không tin thường nào bị báo nguy hiểm; gom cụm 200 vụ giả lập đúng 5/5 cụm cài sẵn.

Giới hạn đã biết:
- Luật sàn từ khóa vẫn đẩy một số lời cảnh báo hay bài báo kể lại chiêu lừa lên mức nguy hiểm (3 trong bộ mới). Chấp nhận để lệnh ẩn không hạ được mức; câu phủ định sát hành động ("tuyệt đối không cung cấp mã OTP", "ngân hàng không bao giờ yêu cầu...") chỉ nâng lên mức đáng ngờ.
- Terra chậm hơn DeepSeek khoảng 2-3 lần. Màn "Đang xử lý" cần hiện tiến trình.
- Ngân hàng của nạn nhân đọc từ ảnh có thể sai, nên đơn tra soát lấy từ form người dùng nhập.

## Dữ liệu gửi ra ngoài

Gửi tới OpenAI (hoặc DeepInfra nếu dùng DeepSeek): ảnh chứng cứ (đã thu nhỏ, xóa EXIF và vị trí GPS), văn bản người dùng dán vào, lời kể, tin nhắn cần kiểm tra, và dữ kiện dạng số của vụ. Ảnh biên lai và lời kể có thể chứa họ tên hay số tài khoản của nạn nhân, nên các thông tin đó có thể đi kèm ảnh.

Không gửi: thông tin người dùng nhập trên form (họ tên, CCCD, số điện thoại, địa chỉ của nạn nhân và người thân). Code chỉ chèn các thông tin này vào hồ sơ sau khi model viết xong.

Yêu cầu tới OpenAI luôn đặt `store: false` (không lưu hội thoại phía OpenAI để gọi tiếp). Nhóm cần đọc lại chính sách dữ liệu API của OpenAI trước khi nộp. Màn đồng ý (F-09) nêu tên dịch vụ đang dùng (giao diện thử lấy theo model đang chọn).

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
