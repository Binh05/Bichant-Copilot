# Hợp đồng dữ liệu giữa agent (A), backend (B) và giao diện (C)

> Từ 03/12/2026: giao diện (C) gọi API của B, không đọc các schema này trực tiếp. Cách nối thư viện vào backend của B ở
> `agent/docs/integration-backend.md`; cách hiện dữ liệu AI trên giao diện ở `agent/docs/integration-frontend.md`. Thư
> mục này vẫn là mô tả chuẩn dữ liệu bên trong thư viện, để B tra khi viết code nối.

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
| `Cluster`, `ClusterSummary` (bàn điều tra, F-11, F-12) | **Mới**, B xem định dạng `Cluster` |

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

**Thông tin nạn nhân** (`Victim`) do người dùng tự nhập trên form. Schema chặt (số tài khoản 6-19 chữ số, CCCD 9 hoặc 12 số, điện thoại `0`/`+84` và 9-10 số): form của C nên bỏ khoảng trắng thừa và dấu chấm trong dãy số trước khi gửi, và B trả lỗi theo từng ô thay vì lỗi 500. Bộ đọc không lấy được, vì biên lai chỉ hiện số tài khoản dạng `****7890`. Thông tin này không gửi cho model.

**Câu hỏi** có `field`, `transaction_ids`, `evidence_ids` để C đặt ô nhập và hiện ảnh gốc cạnh câu hỏi. Người dùng trả lời bằng cách sửa trường, đổi vai trò, hoặc tải thêm ảnh. Sau đó B gửi sự kiện `question_answered`.

**Hồ sơ** (`CaseDocuments`) gồm hai loại đơn. Mọi câu chữ cố định, con số và số tiền bằng chữ đã do code điền; B chỉ dựng PDF (quốc hiệu căn giữa, font, chỗ ký), không tự viết thêm câu.
- `police_report` (`PoliceReport`): đơn trình báo gửi công an, theo mẫu đơn trình báo hành vi có dấu hiệu lừa đảo qua mạng. Thứ tự in ghi trong docstring của `PoliceReport`. Chỉ `narrative` (mục diễn biến) do AI viết. Đơn không kết luận ai phạm tội và không trích điều luật. `suspect_contacts` do AI đọc từ ảnh và chưa qua bước xác nhận: C cho người dùng gạch bỏ trước khi in.
- `dispute_forms` (`DisputeForm`): mỗi ngân hàng của nạn nhân một đơn đề nghị tra soát, theo bố cục mẫu đề nghị tra soát của ngân hàng (Mẫu 08/TKTC): Kính gửi, chủ tài khoản, loại đề nghị, từng giao dịch (số giao dịch, số tiền và số tiền bằng chữ, thời gian, người thụ hưởng, tài khoản và ngân hàng thụ hưởng), nội dung đề nghị, chữ ký chủ tài khoản.
- `tools.report_text` và `tools.dispute_text` in hai đơn ra chữ thường theo đúng thứ tự, để B đối chiếu khi dựng PDF.
- `missing` của từng đơn liệt kê thông tin còn thiếu (ví dụ `victim.date_of_birth`, `filing.police_unit`). Đơn vẫn in được, chỗ thiếu để dòng chấm cho người dùng viết tay.
- Nơi nộp đơn trình báo và địa danh ghi trên đơn nằm ở `CaseState.filing` (`Filing`), người dùng nhập.
- Đây là bản soạn sẵn, không thay mẫu đơn chính thức của ngân hàng hay công an.
- `ready: false` thì chưa cho tải PDF (còn giao dịch chưa xác nhận). `ready: true` nhưng `missing` khác rỗng thì vẫn cho tải, và nhắc người dùng bổ sung tay (ví dụ mã giao dịch, số tài khoản).
- `DisputeForm.total_vnd` là tổng tiền đã chuyển đi qua ngân hàng đó; ghi nhãn "Tổng tiền đã chuyển". Thiệt hại (đã trừ tiền nhận lại) là `CaseDocuments.confirmed_loss_vnd`.

**Lời khuyên có nguồn (02/12):** mọi lời khuyên lấy từ tập kiến thức `knowledge.py` (Ngân hàng Nhà nước, công an, ngân hàng; xem `docs/knowledge-sources.md`). `PlanItem.sources` và `ScamVerdict.sources` là danh sách `SourceRef` (`org`, `title`, `url`, `published`). C hiện một dòng nhỏ "Nguồn: <org>" có link dưới mỗi việc và dưới lời khuyên. `PlanItem.card_id` là mã mục (ví dụ `K-06`) của việc do AI chọn. AI không còn tự viết tiêu đề hay nội dung việc. Màn đầu dùng nguyên câu của mục `K-60` (khung giờ vàng 30 phút, Công an TP.HCM); khi đã quá 30 phút dùng `K-53` (càng báo sớm, khả năng phong tỏa càng cao). Lấy câu và nguồn qua `knowledge.BY_ID[...].text` và `knowledge.source_refs([...])`, không tự viết thêm câu khuyên.

**Hiển thị việc cần làm (02/12):** `PlanItem.due_at` là giờ chính xác; C không in giờ tuyệt đối trên từng việc. Gom việc theo `priority` (1 "Làm ngay", 2 "Trong hôm nay", 3 "Khi có thời gian", việc `done` xuống cuối) và ghi hạn một lần trên đầu nhóm "Làm ngay" dạng "còn 12 phút" (tính từ `due_at` sớm nhất và giờ hiện tại, làm tròn lên như đồng hồ đếm ngược), quá hạn thì "đã quá hạn". Nhóm "Trong hôm nay" không đếm ngược. Trên đầu danh sách ghi "Đã 12 phút kể từ lần chuyển cuối" từ `tools.case_facts(...).minutes_since_last_transfer` và `within_golden_window`. Nguồn hiện tên ngắn `SourceRef.label` (tối đa 2, phần còn lại ghi "và N nguồn khác"); `org` đầy đủ để trong trang chi tiết. Vụ chưa có lời kể thì mời người dùng kể thêm vài câu, vì AI chọn việc thêm dựa trên lời kể.

**Enum mới (02/12):** `ScamType` thêm `impersonation_acquaintance` (giả người thân, bạn bè, sếp) và `recovery_service`; `ContactChannel` thêm `tiktok`; `ScamCategory` thêm `task_or_job`, `investment`, `shopping`. `RuleHit.negated = true` là lần khớp luật nằm trong câu phủ định (thường là lời cảnh báo). C hiển thị tên ngân hàng bằng `schemas.BANK_NAMES` (ví dụ "Vietcombank"), không hiện mã như `VCB`, `CTG`; không hiện nhãn cho `ScamCategory.other`.

**Giờ** luôn có múi giờ, trả về theo giờ Việt Nam (+07:00). **Tiền** là số nguyên, đơn vị đồng.

**Chữ chỉ để hiển thị:** `memo`, `counterparty_name`, `matched_text`, `advice` và lời kể gốc. Đây có thể là chữ của kẻ lừa. C hiển thị dạng văn bản thường, không render HTML.

## Các hàm B gọi

| Hàm | Khi nào |
|---|---|
| `orchestrator.advance(state, event, now=..., client=..., images=..., texts=..., narrative_text=..., on_event=...)` | Mọi sự kiện của vụ. Trả `AgentResult`: lưu `state`, đẩy `events` lên màn "Đang xử lý" (SSE), hiện `new_questions` |
| `orchestrator.prepare_documents(state, now=..., client=...)` | Mở màn hồ sơ. Trả `(CaseDocuments, cảnh báo)`; model chỉ viết mục diễn biến của đơn trình báo khi mọi giao dịch đã xác nhận |
| `checker.check_message(client, text=... hoặc image=...)` | Màn "Kiểm tra tin nhắn". Trả `ScamVerdict`; có `guidance` khi là chiêu "chuyển nhầm". Không cần `session_id` (chỉ áp trần tiền theo ngày); giới hạn lượt mỗi IP do B làm |
| `cluster.case_from_state(state)`, `cluster.group_cases(cases)`, `cluster.summarize_cluster(client, cluster, now=...)` | Bàn điều tra. `case_from_state` đổi vụ thật đã xác nhận thành dữ liệu gom cụm, để vụ giám khảo vừa làm nối vào cụm có sẵn. B có thể tự gom cụm bằng networkx rồi dựng `Cluster` |
| `tools.compute_damage`, `tools.build_timeline`, `tools.case_urgency` | Màn tổng quan và hàng đợi |
| `llm.default_client()` | Tạo client một lần khi khởi động, dùng chung |

**Vụ chỉ có ảnh tin nhắn, chưa có giao dịch** (người dùng có thể chưa chuyển tiền): khi `transactions` rỗng và có `Evidence.doc_type == "chat"`, C hiện lời nhắc "nếu chưa chuyển tiền thì đừng chuyển" và nút gọi `check_message(image=...)` trên chính ảnh đó. Giao diện thử (`devui`) làm mẫu cách này.

**Lưu ý khi gọi `advance`:**
- `evidence_uploaded`: truyền `images`/`texts` của **cả vụ** (ảnh cũ và mới), không chỉ ảnh mới. Bộ đọc đọc lại cả vụ để biết ảnh mới thuộc giao dịch nào, nên không đếm trùng.
- `narrative_submitted`: truyền `narrative_text` (lời kể gốc). Agent không lưu lời kể, chỉ lưu `NarrativeFacts`.
- `question_answered`: B cập nhật trường người dùng sửa (đặt `confirmed`, `edited_by_user`) trước khi gửi sự kiện.
- Ngân hàng của nạn nhân trên đơn tra soát lấy từ `Victim.own_accounts` người dùng nhập, không lấy từ ảnh.
- `now` phải có múi giờ. Mỗi lượt có thể mất 5-30 giây vì gọi model: chạy nền và đẩy `on_event` qua SSE.
- `case_id` phải duy nhất cho mỗi vụ (UUID là được). Trần 40 lần gọi mỗi vụ tính theo ngày.
- **Ca mẫu chị Lan:** ảnh ghi ngày 29/11/2026, lần chuyển cuối 14:48. Truyền `now` = 29/11/2026 15:00 +07:00 (cộng thêm thời gian thật đã trôi trong phiên) để vụ còn trong giờ vàng và hạn 15:18 hiện đúng như kịch bản. Bàn điều tra dùng cùng đồng hồ này.
- Vụ còn câu hỏi chưa trả lời thì `status` là `needs_input`: khi người dùng bỏ qua, gửi `question_answered` với `skipped: true`.

Mọi lỗi model (`LLMError`, kể cả hết ngân sách) đã được xử lý bên trong: vụ chuyển sang nhập tay, kế hoạch mặc định và luật sàn vẫn chạy.

Dữ liệu cho bàn điều tra: `eval/cases/cases.jsonl` (200 vụ giả lập) và `eval/cases/clusters.json` (đáp án 5 cụm, gồm cụm 3 vụ của chị Lan).
