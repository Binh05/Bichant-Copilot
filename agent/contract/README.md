# Hợp đồng dữ liệu giữa agent (A), backend (B) và giao diện (C)

Nguồn duy nhất: `agent/src/giovang_agent/schemas.py`. Thư mục này được sinh từ đó bằng
`.venv\Scripts\python contract\export.py`. Muốn đổi tên hay thêm trường thì báo A, đừng sửa file JSON tay.

- `schemas/*.json`: JSON Schema. C sinh kiểu TypeScript, ví dụ `npx json-schema-to-typescript schemas/CaseState.json`.
- `examples/*.json`: dữ liệu mẫu ca chị Lan, chạy thật qua code. Dùng để dựng màn hình và database trước khi có model.

## Trạng thái

| Phần | Trạng thái |
|---|---|
| `CaseState`, `Transaction`, `Evidence`, `Victim`, `Question`, `PlanItem` | **Đã chốt** |
| `CaseEvent`, `AgentResult`, `AgentEvent` | **Đã chốt** |
| `DamageSummary`, `Timeline`, `CaseDocuments`, `ScamVerdict`, `UrgencyScore` | **Đã chốt** |
| Tóm tắt cụm cho bàn điều tra (F-12) | Chưa có, chờ B chốt dữ liệu đồ thị |

## Những điều B và C cần biết

**Một trường đọc từ ảnh** có dạng `{value, confidence, source_image_id, confirmed, edited_by_user}`.
- C hiện `value` cạnh ảnh `source_image_id`, cho sửa, và có nút xác nhận.
- B đặt `confirmed: true` khi người dùng bấm xác nhận, và đặt `edited_by_user: true` khi họ sửa.
- Agent không bao giờ tự đặt `confirmed`.

**Vai trò giao dịch** (`role`) hiện trên màn xác nhận thành ô "Tính vào thiệt hại".
- `scam_transfer` (chuyển cho kẻ lừa) và `bait_received` (tiền "lãi mồi") là ô bật.
- `unrelated` (dòng sao kê không liên quan) và `duplicate` (bản trùng) là ô tắt.
- Mặc định theo gợi ý của bộ đọc. Người dùng đổi thì B ghi giá trị mới và `confirmed: true`.

**Con số chính thức** (`compute_damage`, `confirmed_only: true`) chỉ tính dòng đã xác nhận chiều, số tiền và vai trò. Chỉ con số này được in vào hồ sơ. Con số tạm tính chỉ dùng cho kế hoạch và hàng đợi, và luôn ghi rõ "tạm tính".

**Thông tin nạn nhân** (`Victim`) do người dùng tự nhập trên form. Bộ đọc không lấy được, vì biên lai chỉ hiện số tài khoản dạng `****7890`. Thông tin này không gửi cho model.

**Câu hỏi** có `field`, `transaction_ids`, `evidence_ids` để C đặt ô nhập và hiện ảnh gốc cạnh câu hỏi. Người dùng trả lời bằng cách sửa trường, đổi vai trò, hoặc tải thêm ảnh. Sau đó B gửi sự kiện `question_answered`.

**Hồ sơ** (`CaseDocuments`):
- Mỗi ngân hàng của nạn nhân một `DisputeForm`. `missing` liệt kê thông tin còn thiếu để C nhắc người dùng.
- Đây là bản soạn sẵn, không thay mẫu đơn của ngân hàng.
- `ready: false` thì chưa cho tải PDF.

**Giờ** luôn có múi giờ, trả về theo giờ Việt Nam (+07:00). **Tiền** là số nguyên, đơn vị đồng.

**Chữ chỉ để hiển thị:** `memo`, `counterparty_name`, `matched_text`, `advice` và lời kể gốc. Đây có thể là chữ của kẻ lừa. C hiển thị dạng văn bản thường, không render HTML.

## Các hàm B gọi

| Hàm | Khi nào |
|---|---|
| `read_case(client, images, texts=..., model=..., case_id=...)` | Người dùng tải ảnh hoặc dán văn bản |
| `analyze_narrative(client, text, ...)` | Người dùng kể lại chuyện (tùy chọn) |
| `advance(state, event, on_event=...)` | Mọi sự kiện của vụ. **Đang làm**, sẽ gói luôn các bước trên |
| `check_message(...)` | Màn "Kiểm tra tin nhắn". **Đang làm**, tạm dùng `tools.evaluate_rules(text)` |
| `tools.compute_damage`, `tools.build_timeline`, `tools.build_documents` | Màn tổng quan và hồ sơ |
| `tools.case_urgency(state, now=..., linked_case_count=...)` | Hàng đợi bàn điều tra |

Mọi lỗi model (`LLMError`, kể cả hết ngân sách) nghĩa là chuyển sang nhập tay. Kế hoạch mặc định và luật sàn vẫn chạy.
