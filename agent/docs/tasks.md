# Phần AI Agent: việc cần làm

Hạn nộp 23:59 ngày 03/12/2026. Khóa code tối 02/12 để còn quay video và nộp.
Hướng làm: LLM là phần cốt lõi; code chỉ giữ bất biến (xem `design.md` mục 1).

## Bước 0: dọn code cho hướng LLM là chính (xong)
- [x] Schema: `TxRole` thay cho `related`/`duplicate_of`/`not_duplicate_of`; `CaseReading` (đọc cả vụ), `PlanDraft`, `MessageVerdict`, `CaseFacts`, `ReaderDoubt`
- [x] Bỏ đoán trùng bằng ngưỡng thời gian; chỉ gộp cùng mã, lấy giờ sớm nhất (blocker 2 của review lần 2)
- [x] Kế hoạch: 4 việc bắt buộc + áp `PlanDraft` + lọc số điện thoại, tài khoản, link
- [x] Luật lừa đảo thu còn 4 mẫu sàn
- [x] Bỏ dòng không có số tiền khi nhận đầu ra bộ đọc
- [ ] Gửi `schemas.py` và `design.md` mục 3-4 cho B và C, chốt tên trường
- [ ] Nhóm xác nhận giả định G1-G9 và nội dung 4 việc bắt buộc trong `plan.py`

Số liệu: 149 test qua, độ phủ nhánh 99%.

## Bước 1: lớp gọi LLM và bộ đọc (30/11)
- [x] `llm/`: Bedrock Converse, đếm token và tiền, ngân sách dùng chung qua file log, `structured_call`, `FakeClient` (subagent `llm-layer`)
- [x] `eval/images/`: ảnh giả lập ca chị Lan, ảnh nhiễu, ảnh lệnh ẩn, `expected.json` (subagent `test-images`)
- [x] `eval/messages_holdout.jsonl`: 80 tin, viết độc lập (subagent `holdout-messages`)
- [x] `reader/`: chuẩn bị ảnh an toàn, prompt đọc cả vụ, gọi `CaseReading`
- [x] `narrative/`: lời kể thành `NarrativeFacts`
- [x] `eval/run_reader.py`, `eval/check_bedrock.py`, bộ chấm `evals/reader_eval.py`
- [x] Review giai đoạn 2 (8 mục nên sửa, đã sửa). 242 test qua.
- [ ] **Cần API:** `check_bedrock.py` lấy model id; so sánh Sonnet 5.5 và GPT-6.1 Terra trên bộ ảnh; chốt model
- [ ] **Cần API:** xác minh giá trên trang AWS, và Claude 5.5 nhận `toolResult.status`

## Bước 2: agent (xong 02/12)
- [x] Góc nhìn an toàn, 5 công cụ, vòng lặp tối đa 8 bước, `advance`, `on_event`
- [x] Tải thêm ảnh: đọc lại cả vụ, chỉ bổ sung, không đếm trùng
- [x] Hồ sơ: tường trình do LLM viết, thông tin nạn nhân và người thân do code chèn (F-14)
- [x] `eval/demo.py`: trọn ca chị Lan với model thật
- [x] Review giai đoạn 3 (2 blocker, 2 nên sửa, đã sửa)

## Bước 3: kiểm tra tin nhắn và lớp chặn (xong 02/12)
- [x] `check_message`: LLM + luật sàn, văn bản và ảnh; hướng dẫn "chuyển nhầm" (US-08)
- [x] Lớp chặn số liệu (cả số viết bằng chữ) và chính tả
- [x] 10 ca tấn công lệnh ẩn, đo cả văn bản và ảnh
- [x] Đo trên 80 tin giữ lại

## Bước 4: bàn điều tra (xong 02/12)
- [x] 200 vụ giả lập, 5 cụm có đáp án; `group_cases` tham chiếu
- [x] `summarize_cluster`: đề nghị phối hợp mỗi ngân hàng một bản

## Bước 5: tích hợp và gia cố
- [x] Model: DeepSeek V4.1 Flash trên DeepInfra; đo lại bộ đọc 8 ca, demo, tấn công
- [x] README phần AI, cập nhật hợp đồng
- [ ] B nối `advance` vào API, SSE cho nhật ký; khóa DeepInfra dài hạn trên bản triển khai
- [ ] Nhóm xác nhận G1-G9, 4 việc bắt buộc, công thức điểm khẩn; màn đồng ý F-09 nêu DeepInfra
- [ ] Khóa code

## Quy trình mỗi bước

1. Test trước cho phần code. Phần gọi model test bằng `FakeClient`, sau đó đo thật.
2. Chạy toàn bộ test.
3. Một vòng review (agent `reviewer`). Chỉ sửa lỗi ảnh hưởng kịch bản giám khảo, dữ liệu thật dễ gặp, cách ly an toàn, hoặc con số tiền và hạn.
4. Đánh dấu ở file này, ghi số liệu đo được. Commit trên nhánh `feat/agent-*`, mở PR cuối bước.

## Cách chạy test

```powershell
cd agent
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```
