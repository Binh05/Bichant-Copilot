# Nối thư viện agent vào backend

Tài liệu cho B. Thư viện `giovang_agent` (thư mục `agent/`) là Python thuần, chạy trong cùng tiến trình với FastAPI.
Không có service riêng, không có hàng đợi. Contract dữ liệu đầy đủ ở `agent/contract/` (schema JSON và ví dụ).

Theo `backend/docs/implementation-plan.md`, backend xử lý đồng bộ trong request và không dùng SSE. Tài liệu này bám
theo cách đó: mỗi endpoint gọi một hàm của thư viện rồi trả kết quả trong response.

## 1. Cài đặt

`backend/pyproject.toml`:

```toml
[project]
dependencies = [
    # ... các gói hiện có
    "giovang-agent",
]

[tool.uv.sources]
giovang-agent = { path = "../agent", editable = true }
```

Dockerfile build từ thư mục gốc repo (cần thấy cả `agent/` và `backend/`):

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY agent/ /app/agent/
COPY backend/ /app/backend/
RUN pip install --no-cache-dir uv && cd /app/backend && uv sync --frozen --no-dev
WORKDIR /app/backend
CMD ["uv", "run", "fastapi", "run", "app/main.py", "--port", "8000"]
```

`docker-compose.yml`: đặt `build.context: .` và `dockerfile: backend/Dockerfile`.

Các file rỗng trong `backend/app/agent/` và `backend/app/platform/llm/` không cần nữa: phần đó nằm trong thư viện.

## 2. Biến môi trường

| Biến | Giá trị | Ghi chú |
|---|---|---|
| `OPENAI_API_KEY` | khóa OpenAI | Bắt buộc. Không log, không đưa vào image |
| `GIOVANG_MODEL_ID_GPT_6_1_TERRA` | `gpt-6.1-terra` | Bắt buộc |
| `GIOVANG_READER_MODEL`, `GIOVANG_AGENT_MODEL`, `GIOVANG_CHECKER_MODEL` | `gpt-6.1-terra` | Bỏ trống thì mặc định là Terra |
| `GIOVANG_DAILY_BUDGET_USD` | ví dụ `5` | Trần tiền mỗi ngày (giờ Việt Nam). Vượt thì model tắt, vụ chuyển sang nhập tay |
| `GIOVANG_MAX_CALLS_PER_CASE` | `40` | Trần số lần gọi mỗi vụ mỗi ngày |
| `GIOVANG_USAGE_LOG` | ví dụ `/data/usage.jsonl` | Sổ chi tiêu (chỉ số và id, không có nội dung). Mọi worker phải dùng chung một file trên volume bền để trần tiền đúng |
| `DEEPINFRA_API_KEY`, `GIOVANG_MODEL_ID_DEEPSEEK_V4_1_FLASH` | tùy chọn | Model dự phòng. Đổi 3 biến `GIOVANG_*_MODEL` sang `deepseek-v4.1-flash` |

Chi phí đo thật: khoảng 0,013 USD một vụ trọn vẹn, 0,0017 USD một lần kiểm tra tin nhắn. Ca dài như ca chị Lan (6 ảnh,
tải ảnh chụp lại, kể lại) khoảng 0,06 USD. Sản phẩm chạy tới hết 11/12: đặt trần theo số vụ dự kiến mỗi ngày.

## 3. Ba điều cần biết trước khi viết endpoint

1. **Thư viện là code đồng bộ** (gọi HTTP chặn). Endpoint gọi thư viện viết bằng `def` (FastAPI tự chạy trong
   threadpool) hoặc bọc bằng `await run_in_threadpool(...)`. Không gọi thẳng trong `async def`.
2. **Thời gian chờ.** Đọc ảnh mất khoảng 14 giây (chậm nhất khoảng 30 giây), một lượt tải ảnh có cả agent mất
   30-40 giây. Timeout ở proxy và ở frontend phải từ 120 giây trở lên. C hiện màn "Đang xử lý" trong lúc chờ.
3. **Client model:** tạo `default_client()` cho mỗi request (rẻ, tạo lười). Không dùng chung một client giữa các
   luồng, vì transport đóng kết nối sau mỗi lần gọi.

## 4. Lưu trạng thái vụ

Toàn bộ trạng thái vụ là một `CaseState` (`contract/schemas/CaseState.json`). Đề xuất thêm một cột:

```sql
ALTER TABLE cases ADD COLUMN agent_state JSONB NOT NULL DEFAULT '{}'::jsonb;
```

- Ghi: `case.agent_state = result.state.model_dump(mode="json")`.
- Đọc: `CaseState.model_validate(case.agent_state)`.
- Khóa dòng (`SELECT ... FOR UPDATE`) suốt lúc gọi thư viện, như kế hoạch của B đã ghi.
- Các bảng chuẩn hóa (`transactions`, `fields`, `action_items`...) nếu vẫn cần cho bàn điều tra thì là bản chiếu
  từ `agent_state`, ghi lại sau mỗi lần gọi. Mục 7 ghi các chỗ lệch.
- Ảnh vẫn ở kho file của B. Thư viện chỉ cần bytes khi đọc: `CaseImage(image_id=evidence.id, data=..., mime=...)`.
- Id do B sinh (UUID dùng được). `case_id`, id chứng cứ phải khớp `^[A-Za-z0-9_-]{1,40}$`.

Thông tin nạn nhân nhập trên form (`Victim`, `Filing`, `Helper`) lưu trong `CaseState` nhưng không bao giờ đi vào
prompt. Lời kể gốc không lưu: chỉ truyền vào lúc gọi.

## 5. Endpoint của B và hàm cần gọi

Import: `from giovang_agent.orchestrator import advance, prepare_documents`, `from giovang_agent import tools`,
`from giovang_agent.checker import check_message`, `from giovang_agent.llm import default_client`,
`from giovang_agent.reader import CaseImage, CaseText`, `from giovang_agent.schemas import ...`.

| Endpoint | Gọi | Ghi chú |
|---|---|---|
| `GET /emergency-checklist` | `tools.build_plan([], now=now)` | Không gọi model. Trả 4 việc bắt buộc kèm `sources`. `scenario=wrong_transfer`: dùng `checker.MISTAKEN_TRANSFER_GUIDANCE` và nguồn `knowledge.source_refs(["K-21", "K-22"])` |
| `POST /cases` | `CaseState(case_id, created_at=now, consent_at=now, helper=Helper(...), plan=tools.build_plan([], now=now))` | Thông tin nạn nhân, nơi nộp đơn (`Victim`, `Filing`) có thể nhận ở đây hoặc PATCH sau |
| `POST /evidence/images`, `/evidence/text` | Thêm `Evidence(id, kind="image"/"text", sha256, mime, size_bytes)` vào `state.evidence` | Chưa gọi model |
| `POST /processing` | `advance(state, {"type": "evidence_uploaded", "evidence_ids": [id mới]}, now=now, client=default_client(), images=[ẢNH CỦA CẢ VỤ], texts=[VĂN BẢN CỦA CẢ VỤ])` | Truyền **toàn bộ** ảnh của vụ, không chỉ ảnh mới: bộ đọc đọc lại cả vụ để không đếm trùng. Trả `AgentResult`: lưu `state`, trả `events` (danh sách "AI đã làm gì", C hiện sau khi xong) và `new_questions` |
| (đề xuất thêm) `POST /narrative` | `advance(state, {"type": "narrative_submitted"}, now=now, client=..., narrative_text=lời_kể)` | Lời kể giúp AI chọn việc trong kế hoạch và viết mục diễn biến. Không lưu lời kể |
| `GET /review` | Đọc `state.transactions`, `state.questions` | Mỗi trường là `Extracted`: `value`, `confidence`, `confirmed`, `source_image_id`. `reader_doubts` cho biết chỗ AI không chắc |
| `PATCH /fields/{field_id}`, `PATCH /transactions/{id}` | Sửa `Extracted` (đặt `value`, `confirmed=True`, `edited_by_user=True` nếu người dùng sửa), rồi `advance(state, {"type": "fields_confirmed", "transaction_ids": [...]}, now=now)` | Không cần client: phần này chỉ chạy code. Gợi ý `field_id = "<tx_id>.<tên trường>"` |
| `PUT /follow-up-questions/{id}/answer` | Ghi câu trả lời vào trường mà `Question.field` và `transaction_ids` trỏ tới (hoặc nhận ảnh mới qua `POST /processing`), rồi `advance(state, {"type": "question_answered", "question_id": id}, now=now, client=...)` | Agent có thể hỏi tiếp tối đa 3 câu cả vụ và lập lại kế hoạch |
| `PUT /follow-up-questions/{id}/skip` | `advance(state, {"type": "question_answered", "question_id": id, "skipped": True}, now=now, client=...)` | |
| `POST /confirm` | `tools.is_fully_confirmed(state.transactions)` | False thì trả `422 CASE_NOT_CONFIRMABLE` kèm các giao dịch chưa xác nhận. `state.status` thành `ready` khi đủ |
| `GET /timeline` | `tools.build_timeline(state.transactions, confirmed_only=True)`, `tools.compute_damage(state.transactions, confirmed_only=True)` | `total_out_vnd`, `total_in_vnd`, `net_loss_vnd` ứng với `total_outgoing_vnd`, `total_incoming_vnd`, `loss_vnd` |
| `GET /action-items` | `state.plan` | Mỗi việc có `sources` (C hiện "Nguồn: ..." kèm link). **`priority` 1 là gấp nhất**: sắp xếp tăng dần, ngược với `priority DESC` trong tài liệu của B |
| `PATCH /action-items/{id}` | `advance(state, {"type": "plan_item_toggled", "item_id": id, "done": True}, now=now)` | Thư viện chỉ có xong / chưa xong; `skipped` của B lưu riêng ở B |
| `POST /documents` | `prepare_documents(state, now=now, client=...)` | Trả `(CaseDocuments, cảnh báo)`. Chỉ khi `ready`. Xem mục 6 |
| `POST /scam-checks/message` | `check_message(client, text=...)` hoặc `check_message(client, image=CaseImage(...))` | Trả `ScamVerdict`: `risk`, `categories`, `advice`, `guidance` (khi là "chuyển nhầm"), `sources`. Không cần `session_id`; giới hạn số lần mỗi IP do B làm |
| Bàn điều tra | `cluster.case_from_state(state)`, `cluster.group_cases(cases)`, `cluster.summarize_cluster(client, cluster, now=now)` | Chỉ vụ đã xác nhận |
| Hàng đợi | `tools.case_urgency(state, now=now)` | Điểm 0-100 kèm lý do |

`now` luôn có múi giờ (`datetime.now(VN_TZ)`, `VN_TZ` trong `giovang_agent.schemas`).

Model lỗi, mất mạng hay hết trần tiền đều không ném lỗi ra endpoint. `advance` trả về `events` có `kind="error"`, vụ
chuyển sang nhập tay, kế hoạch mặc định vẫn có. Endpoint vẫn trả 200.

## 6. Hồ sơ PDF

`CaseDocuments` đã có đủ câu chữ, con số và số tiền bằng chữ. B chỉ dựng trang (quốc hiệu căn giữa, font tiếng Việt,
chỗ ký), không viết thêm câu.

| `document_types` của B | Khối dữ liệu | Thứ tự in tham khảo |
|---|---|---|
| `statement` | `police_report` (đơn trình báo) | `tools.report_text(docs.police_report)` |
| `trace_request` (mỗi ngân hàng một file) | `dispute_forms[i]` (đơn đề nghị tra soát) | `tools.dispute_text(form)` |
| `evidence_index` | `evidence_list` | |

- Chỗ thiếu thông tin in dòng chấm `………………` (đã có trong dữ liệu). `missing` của từng đơn liệt kê chỗ thiếu để C
  nhắc người dùng.
- `ready=false`: chưa cho tải.
- Câu miễn trừ của B ("Tài liệu do Giờ Vàng hỗ trợ soạn...") đặt cuối trang, cạnh `DisputeForm.note`.

## 7. Chỗ lệch giữa `backend/alembic/schema.sql` và contract

| Chỗ | Contract của agent | DB hiện tại | Đề xuất |
|---|---|---|---|
| Số tiền, giờ giao dịch | Có thể trống tới khi người dùng xác nhận | `amount_vnd`, `occurred_at` NOT NULL | Cho phép NULL, hoặc chỉ chiếu giao dịch đã xác nhận |
| Chiều tiền | `out`, `in` | `outgoing`, `incoming` | Đổi khi chiếu |
| Độ tin cậy | `high`, `medium`, `low` | số | Đổi khi chiếu |
| Xác nhận | Từng trường có `confirmed` | Chỉ `is_confirmed` cả giao dịch | Giữ chi tiết trong `agent_state` |
| Số tài khoản | Số đầy đủ (chỉ người dùng và đơn thấy) | `masked_value` | Che khi chiếu ra bàn điều tra |
| Câu hỏi | `gap_code`, `field`, `transaction_ids`, `evidence_ids` | Thiếu `gap_code` | Thêm cột, hoặc chỉ dùng `agent_state` |
| Việc trong kế hoạch | `id` ổn định (`call_bank_hotline:VCB`), `priority` 1 gấp nhất, `sources`, `card_id` | Không có id ổn định, `priority DESC` | Dùng `id` của agent; đảo chiều sắp xếp |
| Trạng thái vụ | `new`, `reading`, `needs_input`, `needs_review`, `ready`, `closed` | `created`, `processing`, `needs_followup`, `needs_review`, `confirmed`, `ready`, `closed` | `needs_input` ứng với `needs_followup`; `confirmed` là bước của B |

## 8. Thử nhanh

```powershell
cd agent
.venv\Scripts\python -m pytest -q -p no:cacheprovider     # 426 test, không gọi mạng
.venv\Scripts\python eval\demo.py                          # trọn ca chị Lan, gọi model thật (khoảng 0,06 USD)
.venv\Scripts\streamlit run devui\app.py                   # giao diện thử: làm mẫu cách gọi thư viện
```

`devui/app.py` gọi thư viện đúng như endpoint sẽ gọi. Khi không chắc cách dùng một hàm, xem ở đó.
