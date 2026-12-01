# Phần AI Agent: việc cần làm

Hạn nộp 23:59 ngày 03/12/2026. Khóa code tối 02/12 để còn quay video và nộp.

## Giai đoạn 0: hợp đồng dữ liệu (29/11)
- [x] `schemas.py`: giao dịch, chứng cứ, chỗ thiếu, câu hỏi, kế hoạch, sự kiện, kết quả
- [x] Sửa theo review lần 1: `related`, `duplicate_of`, `not_duplicate_of`, `conflicting_fields`, danh sách `Bank`, liên hệ theo loại, `EntityId`, `ReaderOutput` không có cờ xác nhận, `NarrativeFacts`
- [ ] Gửi `schemas.py` và `design.md` mục 3-4 cho B và C, chốt tên trường
- [ ] Nhóm xác nhận các giả định G1-G9 trong `requirements.md`

## Giai đoạn 1: công cụ tính toán (29-30/11)
- [x] `money.py`: tập giao dịch được tính kèm lý do loại; thiệt hại chính thức và tạm tính
- [x] `timeline.py`: dòng thời gian cùng tập với thiệt hại, giờ Việt Nam, lần chuyển cuối
- [x] `dedupe.py`: ảnh trùng, luôn gộp cùng mã, cụm nghi trùng, ghi câu trả lời trùng/khác
- [x] `gaps.py`: thiếu, chắc chắn thấp, mâu thuẫn, nghi trùng, giờ ở tương lai; tối đa 3 câu
- [x] `scam_rules.py`: 3 nhóm lừa lần hai, có và không dấu, không vắt qua tin nhắn, hạ mức lời cảnh báo
- [x] `urgency.py`: điểm khẩn kèm lý do (công thức tạm, G1)
- [x] `plan.py`: việc theo tình huống và lời kể, hạn do code tính, kéo sớm hạn khi có chứng cứ mới
- [x] `intake.py`: nhận JSON bộ đọc, giá trị sai chỉ làm rỗng trường đó
- [x] `eval/messages.jsonl` + `eval/run_rules.py`: 61 tin nhắn tự viết
- [x] Review lần 1 (26 mục) đã sửa; xem `momo/reviews/`
- [ ] Nhóm đọc lại nội dung mẫu việc trong `plan.py`

Số liệu hiện tại: 196 test qua, độ phủ nhánh 99%. Bộ tin nhắn: 26/26 tin lừa ra HIGH, 0/27 tin bình thường ra HIGH (bộ tự viết, chưa phải dữ liệu thật).

## Giai đoạn 2: bộ đọc và bộ phân tích lời kể (30/11)
- [ ] Làm 6 ảnh ca chị Lan (1 ảnh cắt mất mã giao dịch), 3 ảnh nhiễu, 1 ảnh chứa lệnh ẩn
- [ ] Script so sánh Haiku 5.5, GPT-6.1 Terra, Nova 2 Lite: đúng tiền và giờ, đúng schema, độ trễ, token
- [ ] `llm/`: adapter Bedrock Converse, timeout, thử lại, đếm token và tiền
- [ ] `reader/`: thu nhỏ ảnh, xóa EXIF, gọi model không công cụ với schema `ReaderOutput`, qua `parse_reader_output`
- [ ] `narrative/`: lời kể thành `NarrativeFacts`, không công cụ; 10 lời kể mẫu để thử

## Giai đoạn 3: agent (30/11-01/12)
- [ ] Góc nhìn an toàn của `CaseState` cho prompt (chỉ các trường ở `design.md` mục 5)
- [ ] Vòng lặp `advance(state, event)`, giới hạn số bước, nhật ký từng bước
- [ ] Chạy hết ca chị Lan bằng dòng lệnh, gồm hỏi bù mã giao dịch bị cắt

## Giai đoạn 4: kiểm tra tin nhắn và chính sách (01/12)
- [ ] `check_message`: luật, rồi bộ phân loại model không công cụ; đo trên `messages.jsonl`
- [ ] Lớp chặn: số trong văn bản khớp `compute_damage` chính thức, chỉ trường đã xác nhận, không hành động ra ngoài
- [ ] Bộ tấn công injection đầu tiên (10 ca)

## Giai đoạn 5: bàn điều tra (01-02/12)
- [ ] `summarize_cluster` và soạn đề nghị phối hợp, kiểm tra số liệu bằng code

## Giai đoạn 6: gia cố (02/12)
- [ ] Bộ đánh giá: 30 ca, bộ tấn công, 200 vụ
- [ ] Giới hạn chi tiêu, đường dự phòng khi model lỗi
- [ ] Phần AI trong README: model, chi phí đo được, kết quả đánh giá, công cụ AI đã dùng

## Quy trình mỗi giai đoạn

1. Đọc lại điều kiện hoàn thành của giai đoạn.
2. Viết test trước, gồm cả dữ liệu bẩn (chưa xác nhận, trùng, lệch giờ, sai định dạng), không chỉ ca mẫu.
   Phần gọi model test bằng model giả trả lời theo kịch bản; sau đó chạy thật vài ca.
3. Code đến khi test qua, chạy toàn bộ test và `eval/run_rules.py`.
4. Chạy review độc lập trên nhánh; sửa hết blocker và mục nên sửa trước khi mở PR.
5. Đánh dấu xong ở file này, ghi số liệu đo được.
6. Mỗi việc một commit (`feat(agent): ...`), trên nhánh `feat/agent-*`. Cuối giai đoạn mở PR vào `main`.

## Cách chạy test

```powershell
cd agent
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
.venv\Scripts\python eval\run_rules.py
```
