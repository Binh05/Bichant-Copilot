# Phần AI Agent: việc cần làm

Hạn nộp 23:59 ngày 03/12/2026. Khóa code tối 02/12 để còn quay video và nộp.

## Giai đoạn 0: hợp đồng dữ liệu (29/11)
- [x] `schemas.py`: giao dịch, chứng cứ, chỗ thiếu, câu hỏi, kế hoạch, sự kiện, kết quả
- [ ] Gửi `schemas.py` và `design.md` mục 3 cho B và C, chốt tên trường
- [ ] Nhóm xác nhận các giả định G1-G7 trong `requirements.md`

## Giai đoạn 1: công cụ tính toán (29-30/11)
- [x] `money.py`: thiệt hại, ca chị Lan ra đúng 6.440.000đ
- [x] `timeline.py`: dòng thời gian, thời điểm chuyển cuối
- [x] `dedupe.py`: ảnh trùng, gộp giao dịch cùng mã
- [x] `gaps.py`: trường thiếu, chắc chắn thấp, mâu thuẫn, nghi trùng; chọn tối đa 3 câu
- [x] `scam_rules.py`: 3 nhóm lừa lần hai, có và không dấu
- [x] `urgency.py`: điểm khẩn kèm lý do (công thức tạm, G1)
- [x] `plan.py`: việc cần làm theo tình huống, hạn do code tính (nội dung mẫu việc chờ nhóm đọc lại)

## Giai đoạn 2: bộ đọc (30/11)
- [ ] Làm 6 ảnh ca chị Lan (1 ảnh cắt mất mã giao dịch), 3 ảnh nhiễu, 1 ảnh chứa lệnh ẩn
- [ ] Script so sánh Haiku 5.5, GPT-6.1 Terra, Nova 2 Lite: đúng tiền và giờ, đúng schema, độ trễ, token
- [ ] `llm/`: adapter Bedrock Converse, timeout, thử lại, đếm token và tiền
- [ ] `reader/`: thu nhỏ ảnh, gọi model không công cụ, kiểm tra schema, giá trị sai thành trường thiếu

## Giai đoạn 3: agent (30/11-01/12)
- [ ] Góc nhìn an toàn của `CaseState` cho prompt
- [ ] Vòng lặp `advance(state, event)`, giới hạn số bước, nhật ký từng bước
- [ ] Chạy hết ca chị Lan bằng dòng lệnh, gồm hỏi bù mã giao dịch bị cắt

## Giai đoạn 4: kiểm tra tin nhắn và chính sách (01/12)
- [ ] `check_message`: luật, rồi bộ phân loại model không công cụ
- [ ] Lớp chặn: số trong văn bản khớp code, chỉ trường đã xác nhận, không hành động ra ngoài
- [ ] Bộ tấn công injection đầu tiên (10 ca)

## Giai đoạn 5: bàn điều tra (01-02/12)
- [ ] `summarize_cluster` và soạn đề nghị phối hợp, kiểm tra số liệu bằng code

## Giai đoạn 6: gia cố (02/12)
- [ ] Bộ đánh giá: 30 ca, bộ tấn công, 200 vụ
- [ ] Giới hạn chi tiêu, đường dự phòng khi model lỗi
- [ ] Phần AI trong README: model, chi phí đo được, kết quả đánh giá, công cụ AI đã dùng

## Quy trình mỗi giai đoạn

1. Đọc lại điều kiện hoàn thành của giai đoạn.
2. Viết test trước. Phần gọi model test bằng model giả trả lời theo kịch bản; sau đó chạy thật vài ca.
3. Code đến khi test qua, chạy toàn bộ test.
4. Đánh dấu xong ở file này, ghi số liệu đo được.
5. Mỗi việc một commit (`feat(agent): ...`), trên nhánh `feat/agent-*`. Cuối giai đoạn mở PR và review trước khi merge.

## Cách chạy test

```powershell
cd agent
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```
