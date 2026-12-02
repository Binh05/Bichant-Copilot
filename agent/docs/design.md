# Phần AI Agent: thiết kế

## 1. Nguyên tắc

**LLM là phần cốt lõi.** Mọi việc cần hiểu ngôn ngữ, so sánh chứng cứ hay phán đoán theo tình huống là việc của LLM. Code không đoán thay LLM bằng ngưỡng hay mẫu viết theo từng câu.

**Code giữ bất biến:** cộng trừ tiền, đổi mức gấp thành giờ, chỉ dữ liệu đã xác nhận mới vào hồ sơ, giới hạn câu hỏi, bước, tiền, kiểm schema đầu ra của model, và cách ly chữ từ ảnh hay lời kể khỏi agent.

| Việc | Ai làm | Đầu ra |
|---|---|---|
| Đọc mọi ảnh của vụ trong một lần gọi: giao dịch nào, xuất hiện ở ảnh nào, vai trò, chỗ không chắc | LLM, không công cụ | `CaseReading` |
| Phân tích lời kể | LLM, không công cụ | `NarrativeFacts` (chỉ enum) |
| Chọn hỏi gì, viết câu hỏi | LLM (agent) | mã chỗ thiếu + lời |
| Lập kế hoạch theo dữ kiện và lời kể | LLM (agent) | `PlanDraft` (mức gấp, không có giờ) |
| Viết tường trình, tóm tắt cụm | LLM (agent) | văn bản |
| Phân loại tin nhắn mới | LLM, không công cụ | `MessageVerdict` |
| Tiền, dòng thời gian, hạn, dữ kiện vụ | code | `DamageSummary`, `Timeline`, `CaseFacts` |
| Gộp bản ghi cùng mã giao dịch | code (quy tắc: mã do ngân hàng cấp là duy nhất) | |
| Việc bắt buộc trong kế hoạch, lọc số điện thoại và link model tự viết | code | |
| Luật sàn cho tin nhắn (4 mẫu) | code, dùng làm mức sàn và dự phòng | |
| Giới hạn 3 câu, số bước, tiền mỗi ngày | code | |

## 2. Cấu trúc

```
agent/src/giovang_agent/
  schemas.py        # hợp đồng dữ liệu: B, C và mọi đầu ra của LLM
  tools/            # Python thuần, không gọi model
    _time.py        # giờ vàng, múi giờ, giờ ở tương lai
    intake.py       # kiểm từng trường của CaseReading
    dedupe.py       # ảnh trùng; gộp cùng mã (lấy giờ sớm nhất)
    money.py        # tập giao dịch được tính, thiệt hại
    timeline.py     # dòng thời gian, lần chuyển cuối
    gaps.py         # chỗ thiếu, giới hạn và lớp chặn câu hỏi
    plan.py         # dữ kiện vụ, việc bắt buộc, áp PlanDraft, lọc nội dung
    scam_rules.py   # luật sàn
    urgency.py      # điểm khẩn
  llm/              # (giai đoạn 2) Bedrock Converse, structured_call, ngân sách, FakeClient
  reader/           # (giai đoạn 2) chuẩn bị ảnh, prompt, gọi CaseReading
  narrative/        # (giai đoạn 2) lời kể -> NarrativeFacts
  orchestrator/     # góc nhìn an toàn, công cụ agent, vòng lặp, advance, tường trình
  checker/          # check_message: LLM + luật sàn, văn bản hoặc ảnh
  policy/           # kiểm số liệu và chính tả trong văn bản model viết
  cluster/          # gom cụm tham chiếu, tóm tắt cụm và đề nghị phối hợp
eval/
  messages.jsonl          # bộ tin nhắn phát triển
  messages_holdout.jsonl  # (đang làm) bộ giữ lại, viết độc lập
  images/                 # (đang làm) ảnh giả lập + expected.json
```

## 3. Giao diện cho backend

| Hàm | Trạng thái | Dùng cho |
|---|---|---|
| `tools.parse_case_reading(raw, image_ids=...)`, `tools.to_case_records(reading)` | xong | F-03 |
| `tools.merge_transactions(transactions)` | xong | F-03, F-05 |
| `tools.compute_damage(transactions)`, `tools.build_timeline(transactions)` | xong | F-05 |
| `tools.find_gaps(transactions, evidence, now=...)` | xong | F-04 |
| `tools.askable_gaps(gaps, state.questions)`, `tools.accept_questions(codes, gaps, state.questions)` | xong | F-04: LLM chọn, code chặn |
| `tools.case_facts(transactions, now=...)` | xong | F-07: dữ kiện cho LLM |
| `tools.build_plan(transactions, now=..., draft=..., previous=...)` | xong | F-07 |
| `tools.evaluate_rules(text)` | xong | F-08: luật sàn |
| `tools.case_urgency(state, now=..., linked_case_count=...)` | xong | F-10 |
| `read_case(images) -> CaseReading` | giai đoạn 2 | F-03 |
| `analyze_narrative(text) -> NarrativeFacts` | giai đoạn 2 | F-07 |
| `advance(state, event, on_event=...) -> AgentResult` | giai đoạn 3 | F-04, F-06, F-07 |
| `check_message(text hoặc ảnh) -> ScamVerdict` | giai đoạn 4 | F-08 |
| `summarize_cluster(cluster) -> ClusterSummary` | giai đoạn 5 | F-12 |

Agent không đọc hay ghi database. B nạp `CaseState`, gọi `advance`, lưu `AgentResult.state`, đẩy `AgentResult.events` lên màn hình "Đang xử lý". Mọi hàm nhận `now` bắt buộc có múi giờ. Giờ trả ra theo giờ Việt Nam.

## 4. Luồng một vụ

1. B nhận ảnh, kiểm tra loại file và kích thước, tạo `Evidence`, gửi `evidence_uploaded`.
2. Bộ đọc nhìn mọi ảnh trong một lần gọi, trả `CaseReading`. `parse_case_reading` kiểm từng trường: giá trị sai chỉ làm rỗng trường đó. `to_case_records` bỏ dòng không có số tiền và để mọi trường ở trạng thái chưa xác nhận.
3. Nếu nạn nhân kể lại, bộ phân tích lời kể trả `NarrativeFacts`.
4. Code gộp các bản ghi cùng mã, tìm chỗ thiếu, tính `CaseFacts`, lập kế hoạch mặc định ngay.
5. Agent chọn chỗ thiếu để hỏi (tối đa 3 câu), viết lời. Agent lập `PlanDraft` theo dữ kiện và lời kể. Code tính hạn, thêm việc bắt buộc, lọc nội dung.
6. Người dùng xác nhận từng trường và ô "Tính vào thiệt hại" (vai trò). Code tính con số chính thức và dòng thời gian.
7. Agent viết tường trình. Lớp chặn kiểm mọi con số khớp `compute_damage` chính thức.

### Giao dịch nào được tính

Một dòng được tính khi có chiều, số tiền và vai trò `scam_transfer` hoặc `bait_received`. Con số chính thức cần cả ba đã được người dùng xác nhận. Dòng có vai trò `unrelated` hoặc `duplicate` không bao giờ được tính. Vai trò `unclear` chỉ có trong con số tạm tính.

Màn xác nhận hiện vai trò thành ô "Tính vào thiệt hại", mặc định theo gợi ý của bộ đọc (G5). Người dùng bỏ chọn một dòng thì B đặt vai trò `unrelated` hoặc `duplicate`.

## 5. Bảo mật

Lớp phòng thủ chính: **agent không bao giờ nhìn thấy chuỗi đọc từ ảnh hay lời kể**, chỉ thấy số, giờ, enum và mã do code sinh. Model càng giỏi thì càng nghe lời, kể cả lời của kẻ lừa viết trong ảnh.

- Bộ đọc, bộ phân tích lời kể, bộ phân loại tin nhắn: không có công cụ, chỉ trả JSON theo schema. Schema đầu ra không có cờ xác nhận.
- Bộ đọc nhìn cả vụ, nên một ảnh có lệnh ẩn có thể làm lệch cách đọc các ảnh khác. Hậu quả bị chặn ở bước người dùng xác nhận từng dòng trước khi tiền được tính.
- Chỉ hiển thị, không vào prompt: `memo`, `counterparty_name`, `transaction_ref`, giá trị liên hệ, `RuleHit.matched_text`, lời kể gốc, `MessageVerdict.advice`.
- Mã chỗ thiếu chỉ chứa id do backend sinh, tên trường và lý do dạng enum.
- Văn bản LLM viết cho người dùng được lọc bỏ số điện thoại, số tài khoản và link.
- Kết quả kiểm tra tin nhắn không thấp hơn luật sàn.

## 6. Ngân sách
- Model: DeepSeek V4.1 Flash trên DeepInfra cho cả ba việc, suy luận tắt (Claude trên Bedrock bị chặn với tài khoản nhóm). Số đo và chi phí: `agent/README.md`.
- Ảnh thu nhỏ còn khoảng 1500 px, xóa EXIF.
- Giới hạn tiền mỗi ngày và số lần gọi mỗi vụ (40) trong code. Vượt thì tắt model, chuyển nhập tay; kế hoạch mặc định và luật sàn vẫn chạy.
- Ghi token và tiền của từng lần gọi; script đo ghi sổ riêng trong `eval/results/`.
## 7. Kiểm thử

- `tests/`: bất biến của code, gồm dữ liệu bẩn (chưa xác nhận, cùng mã khác số liệu, giờ ở tương lai, đầu ra bộ đọc sai định dạng, nội dung model tự bịa số điện thoại).
- Phần gọi model test bằng `FakeClient`, sau đó đo thật trên `eval/images/` và các bộ tin nhắn.
- Chỉ đưa vào slide các con số đo trên bộ giữ lại.
