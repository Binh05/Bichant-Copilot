# Phần AI Agent: thiết kế

## 1. Nguyên tắc

Việc gì code làm được thì code làm. Code tính tiền, sắp giờ, gộp trùng, tìm chỗ thiếu, tính hạn, điểm khẩn, giới hạn số câu hỏi, và kiểm tra lại mọi thứ model viết ra.

Model làm những việc cần hiểu ngôn ngữ:

| Việc của model | Đầu ra | Có công cụ không |
|---|---|---|
| Đọc ảnh chứng cứ | `ReaderOutput` (số, giờ, mã, enum) | Không |
| Nghe nạn nhân kể và phân tích | `NarrativeFacts` (chỉ enum) | Không |
| Phân loại tin nhắn mới | nhãn enum | Không |
| Viết câu hỏi bù cho chỗ thiếu code đã chọn | lời câu hỏi và lý do | Có (agent) |
| Chọn và sắp xếp việc trong kế hoạch từ bộ mẫu | mã mẫu việc | Có (agent) |
| Soạn tường trình, đơn tra soát | văn bản, lớp chặn kiểm số | Có (agent) |
| Tóm tắt cụm vụ việc | văn bản, lớp chặn kiểm số | Có (agent) |

## 2. Cấu trúc

```
agent/
  src/giovang_agent/
    schemas.py      # hợp đồng dữ liệu với B và C
    tools/          # Python thuần, không gọi model
      _time.py      # khung giờ vàng, múi giờ, giờ ở tương lai
      intake.py     # nhận JSON của bộ đọc, kiểm từng trường
      dedupe.py     # ảnh trùng, gộp cùng mã, cụm nghi trùng, ghi câu trả lời trùng/khác
      money.py      # tập giao dịch được tính, thiệt hại
      timeline.py   # dòng thời gian, lần chuyển cuối
      gaps.py       # chỗ thiếu, mâu thuẫn, nghi trùng, chọn câu hỏi
      scam_rules.py # luật lừa lần hai
      urgency.py    # điểm khẩn
      plan.py       # tình huống, mẫu việc cần làm, hạn
    llm/            # (giai đoạn 2) adapter Bedrock Converse, timeout, đếm token
    reader/         # (giai đoạn 2) bộ đọc ảnh cách ly
    narrative/      # (giai đoạn 2) bộ phân tích lời kể cách ly
    orchestrator/   # (giai đoạn 3) vòng lặp agent
    checker/        # (giai đoạn 4) kiểm tra tin nhắn: luật + model
    policy/         # (giai đoạn 4) lớp chặn
    summarizer/     # (giai đoạn 5) tóm tắt cụm
  tests/
  eval/
    messages.jsonl  # bộ tin nhắn đo luật lừa lần hai
    run_rules.py
```

## 3. Giao diện cho backend

| Hàm | Trạng thái | Dùng cho |
|---|---|---|
| `tools.parse_reader_output(raw)`, `tools.to_case_records(output, evidence_id=...)` | xong | F-03 |
| `tools.merge_transactions(transactions)` | xong | F-03, F-05 |
| `tools.mark_duplicates(...)`, `tools.mark_distinct(...)` | xong | F-04: ghi câu trả lời "trùng" hoặc "khác" |
| `tools.compute_damage(transactions)` | xong | F-05 |
| `tools.build_timeline(transactions)` | xong | F-05 |
| `tools.find_gaps(transactions, evidence, now=...)` | xong | F-04 |
| `tools.select_questions(gaps, state.questions)` | xong | F-04 |
| `tools.build_plan(transactions, now=..., narrative=..., previous=...)` | xong | F-07 |
| `tools.evaluate_rules(text)` | xong | F-08 |
| `tools.case_urgency(state, now=..., linked_case_count=...)` | xong | F-10 |
| `extract(image_bytes, mime) -> ReaderOutput` | giai đoạn 2 | F-03 |
| `analyze_narrative(text) -> NarrativeFacts` | giai đoạn 2 | F-07, F-06 |
| `advance(state, event) -> AgentResult` | giai đoạn 3 | F-04, F-07 |
| `check_message(text) -> ScamVerdict` | giai đoạn 4 | F-08 |
| `summarize_cluster(cluster) -> ClusterSummary` | giai đoạn 5 | F-12 |

Agent không đọc hay ghi database. B nạp `CaseState`, gọi `advance`, rồi lưu `AgentResult.state` và hiển thị `AgentResult.events` trên màn hình "Đang xử lý".

Sự kiện vào `advance` (`CaseEvent`): `evidence_uploaded`, `narrative_submitted`, `fields_confirmed`, `question_answered`, `plan_item_toggled`. Câu trả lời hỏi bù đi vào bằng cách B cập nhật trường, gọi `mark_duplicates` hoặc `mark_distinct`, hoặc thêm ảnh, rồi gửi `question_answered` (giả định G4).

Mọi hàm nhận `now` đều bắt buộc `now` có múi giờ. Mọi giờ trả ra theo giờ Việt Nam.

## 4. Luồng một vụ

1. B nhận ảnh, kiểm tra loại file và kích thước, tạo `Evidence`, gửi `evidence_uploaded`.
2. Bộ đọc trả `ReaderOutput`. `parse_reader_output` kiểm từng trường: giá trị sai định dạng chỉ làm rỗng đúng trường đó. `to_case_records` gắn ảnh nguồn và đặt mọi trường ở trạng thái chưa xác nhận.
3. Nếu nạn nhân kể lại chuyện, bộ phân tích lời kể trả `NarrativeFacts` (kiểu lừa, kênh, đã lộ OTP chưa, đã cài ứng dụng lạ chưa, còn liên lạc không).
4. Code gộp các bản ghi cùng mã giao dịch (`merge_transactions`), rồi tìm chỗ thiếu (`find_gaps`): trường thiếu, mâu thuẫn, cụm nghi trùng, giờ ở tương lai.
5. Code chọn câu hỏi (`select_questions`, tối đa 3 câu mỗi vụ). Agent chỉ viết lời.
6. Người dùng xác nhận từng trường và đánh dấu giao dịch nào thuộc vụ lừa. Code tính thiệt hại và dòng thời gian.
7. Kế hoạch (`build_plan`) được lập ngay từ dữ liệu tạm và lập lại mỗi khi có chứng cứ mới.
8. Agent soạn nội dung hồ sơ. Lớp chặn kiểm tra mọi con số khớp `compute_damage` chính thức.

### Giao dịch nào được tính tiền

`select_counted` là nguồn duy nhất cho thiệt hại, dòng thời gian và lớp chặn. Một giao dịch bị loại kèm lý do (`ExclusionReason`) khi:

| Lý do | Khi nào |
|---|---|
| `duplicate` | người dùng xác nhận là bản trùng (`duplicate_of`) |
| `not_related` | người dùng nói không thuộc vụ lừa, ví dụ dòng lương trên sao kê |
| `missing_data` | thiếu chiều hoặc số tiền |
| `possible_duplicate` | bản ghi phụ trong cụm nghi trùng chưa được trả lời |
| `unconfirmed` | chỉ ở con số chính thức: chưa xác nhận chiều, số tiền hoặc "thuộc vụ lừa" |

Cùng mã giao dịch luôn gộp thành một bản ghi. Không có mã thì không tự gộp: các bản ghi cùng chiều, cùng số tiền, không khác tài khoản nhận, cách nhau ≤ 10 phút (hoặc thiếu giờ) thành một cụm nghi trùng và một câu hỏi.

## 5. Bảo mật

Lớp phòng thủ chính là **agent không bao giờ nhìn thấy chuỗi đọc từ ảnh hay từ lời kể**. Ràng buộc định dạng chỉ là lớp thứ hai.

- **Bộ đọc và bộ phân tích lời kể cách ly:** không có công cụ, chỉ trả JSON theo schema. Đầu ra bộ đọc (`ReaderField`) không có cờ xác nhận; mọi khóa lạ bị bỏ. `related`, `duplicate_of` không thuộc đầu ra bộ đọc.
- **Ràng buộc định dạng:** số tài khoản chỉ gồm chữ số; ngân hàng thuộc danh sách cố định (`Bank`); liên hệ có mẫu riêng cho số điện thoại, tài khoản, link, tên tài khoản mạng xã hội. Mã giao dịch và tên người vẫn có thể chứa vài từ, nên chúng được xếp vào nhóm chỉ hiển thị.
- **Chỉ hiển thị, không vào prompt:** `memo`, `counterparty_name`, `transaction_ref`, giá trị liên hệ, `RuleHit.matched_text`, lời kể gốc.
- **Mã chỗ thiếu an toàn:** chỉ chứa id do backend sinh (`EntityId`) và tên trường do code đặt, ví dụ `conflict:tx-4:amount_vnd`.
- **Góc nhìn an toàn cho agent (giai đoạn 3):** số tiền, giờ, chiều, ngân hàng (enum), trạng thái trường, mã chỗ thiếu, mã tình huống, mã luật. Không có gì khác.
- **Kiểm tra tin nhắn:** luật bằng code chạy trước. Bộ phân loại model là một lời gọi riêng, không công cụ, chỉ trả nhãn enum. Model được nâng mức rủi ro, không được hạ dưới mức của luật mạnh.
- **Không hành động ra ngoài:** các công cụ của agent chỉ đọc và ghi `CaseState` trong bộ nhớ.

## 6. Ngân sách

- Mặc định Claude Haiku 5.5, khoảng 0,008 USD mỗi vụ theo ước tính. Chốt sau khi đo thật.
- Ảnh được thu nhỏ còn khoảng 1500 px cạnh dài trước khi gửi model.
- Bộ đếm chi tiêu trong code: vượt ngưỡng ngày thì tắt model, chuyển sang nhập tay (R6, R8).
- Ghi số token của từng lần gọi để đưa chi phí thật vào README.

## 7. Kiểm thử

- `tests/`: unit test cho mọi công cụ, gồm cả dữ liệu bẩn: chưa xác nhận, trùng, lệch giờ, giờ ở tương lai, dòng không liên quan, đầu ra bộ đọc sai định dạng.
- `eval/messages.jsonl`: 61 tin nhắn do nhóm tự viết (26 tin lừa, 27 tin bình thường, 8 tin mức trung bình). Chạy `python eval/run_rules.py`. Đây chưa phải dữ liệu thật.
- `eval/` (giai đoạn 6): 30 ca, bộ tấn công injection, 200 vụ giả lập. Chỉ đưa vào slide các con số đã chạy qua bộ đánh giá.
