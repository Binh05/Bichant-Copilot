# Phần AI Agent: thiết kế

## 1. Nguyên tắc

Việc gì code làm được thì code làm. Model chỉ làm hai việc: đọc ảnh thành dữ liệu có kiểu, và viết lời (câu hỏi, kế hoạch, tường trình, tóm tắt). Tiền, thời gian, phát hiện thiếu, luật lừa đảo, điểm khẩn và giới hạn số câu hỏi đều là code.

## 2. Cấu trúc

```
agent/
  src/giovang_agent/
    schemas.py      # hợp đồng dữ liệu với B và C
    tools/          # Python thuần, không gọi model
      money.py      # thiệt hại
      timeline.py   # dòng thời gian
      dedupe.py     # ảnh trùng, gộp giao dịch trùng
      gaps.py       # trường thiếu, mâu thuẫn, chọn câu hỏi
      scam_rules.py # luật lừa lần hai
      urgency.py    # điểm khẩn
      plan.py       # tình huống, mẫu việc cần làm, hạn
    llm/            # (giai đoạn 2) adapter Bedrock Converse, timeout, đếm token
    reader/         # (giai đoạn 2) bộ đọc ảnh cách ly
    orchestrator/   # (giai đoạn 3) vòng lặp agent
    checker/        # (giai đoạn 4) kiểm tra tin nhắn
    policy/         # (giai đoạn 4) lớp chặn
    summarizer/     # (giai đoạn 5) tóm tắt cụm
  tests/
  eval/             # (giai đoạn 6) bộ đánh giá
```

## 3. Giao diện cho backend

| Hàm | Trạng thái | Dùng cho |
|---|---|---|
| `tools.compute_damage(transactions)` | xong | F-05 |
| `tools.build_timeline(transactions)` | xong | F-05 |
| `tools.merge_transactions(transactions)` | xong | F-03, F-05 |
| `tools.find_gaps(transactions, evidence)` | xong | F-04 |
| `tools.select_questions(gaps, asked_codes)` | xong | F-04 |
| `tools.evaluate_rules(text)` | xong | F-08 |
| `tools.case_urgency(state, now, linked_case_count)` | xong | F-10 |
| `tools.build_plan(transactions, now, previous=...)` | xong | F-07 |
| `extract(image_bytes, mime) -> list[Transaction], Evidence` | giai đoạn 2 | F-03 |
| `advance(state, event) -> AgentResult` | giai đoạn 3 | F-04, F-07 |
| `check_message(text) -> ScamVerdict` | giai đoạn 4 | F-08 |
| `summarize_cluster(cluster) -> ClusterSummary` | giai đoạn 5 | F-12 |

Agent không đọc hay ghi database. B nạp `CaseState`, gọi `advance`, rồi lưu `AgentResult.state` và hiển thị `AgentResult.events` trên màn hình "Đang xử lý".

Sự kiện vào `advance` (`CaseEvent`): `evidence_uploaded`, `fields_confirmed`, `question_answered`, `plan_item_toggled`. Câu trả lời hỏi bù đi vào bằng cách B cập nhật trường hoặc thêm ảnh, rồi gửi `question_answered`. Agent không nhận chat tự do (giả định G4).

## 4. Luồng một vụ

1. B nhận ảnh, kiểm tra loại file và kích thước, tạo `Evidence`, gửi `evidence_uploaded`.
2. Bộ đọc đọc từng ảnh thành `Transaction` và `Contact`. Giá trị sai định dạng bị bỏ và trở thành trường thiếu.
3. Code gộp giao dịch trùng (`merge_transactions`), rồi tìm chỗ thiếu (`find_gaps`).
4. Code chọn câu hỏi (`select_questions`, tối đa 3 câu mỗi vụ). Agent chỉ viết lời cho câu hỏi đã chọn.
5. Người dùng xác nhận trường. Code tính thiệt hại và dòng thời gian từ trường đã xác nhận.
6. Agent lập kế hoạch và soạn nội dung hồ sơ. Lớp chặn kiểm tra mọi con số trong văn bản khớp với kết quả của code.

## 5. Bảo mật

- **Bộ đọc cách ly:** không có công cụ, chỉ trả JSON theo schema. Các trường có ràng buộc định dạng: số tài khoản chỉ gồm chữ số, mã giao dịch không có khoảng trắng, link và số điện thoại không có khoảng trắng. Một câu lệnh ẩn trong ảnh không vượt qua được các ràng buộc này.
- **Chỉ hiển thị:** `memo` (nội dung chuyển khoản) và `RuleHit.matched_text` là văn bản từ kẻ lừa. Chúng chỉ để hiển thị, không bao giờ vào prompt của agent.
- **Góc nhìn an toàn cho agent (giai đoạn 3):** prompt của agent chỉ chứa số tiền, thời gian, trạng thái trường, mã chỗ thiếu và mã luật. Không chứa tên, nội dung chuyển khoản, link hay tin nhắn.
- **Kiểm tra tin nhắn:** luật bằng code chạy trước. Bộ phân loại model là một lời gọi riêng, không công cụ, chỉ trả nhãn enum. Model được nâng mức rủi ro, không được hạ dưới mức của luật mạnh.
- **Không hành động ra ngoài:** các công cụ của agent chỉ đọc và ghi `CaseState` trong bộ nhớ.

## 6. Ngân sách

- Mặc định Claude Haiku 5.5, khoảng 0,008 USD mỗi vụ theo ước tính. Chốt sau khi đo thật.
- Ảnh được thu nhỏ còn khoảng 1500 px cạnh dài trước khi gửi model.
- Bộ đếm chi tiêu trong code: vượt ngưỡng ngày thì tắt model, chuyển sang nhập tay (R6, R8).
- Ghi số token của từng lần gọi để đưa chi phí thật vào README.

## 7. Kiểm thử

- `tests/`: unit test cho mọi công cụ. Ca chị Lan là ca chuẩn: đã chuyển 6.700.000đ, nhận lại 260.000đ, thiệt hại 6.440.000đ.
- `eval/` (giai đoạn 6): 30 ca, bộ tấn công injection, 200 vụ giả lập. Chỉ đưa vào slide các con số đã chạy qua bộ này.
