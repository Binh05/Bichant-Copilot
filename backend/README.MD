**Run:**

## Cài dependency

```powershell
uv sync
```

```
uv run uvicorn app.main:app --reload
uv run python scripts/eval_30_cases.py
```

## Structure:

```text
backend/
├── pyproject.toml
├── alembic/                        # migration Postgres
├── Dockerfile
├── .env.example
│
├── app/
│   ├── main.py                     # tạo FastAPI, include router của từng feature
│   ├── worker.py                   # tiến trình nền: nhắc việc, tự xóa 24h
│   │
│   ├── core/                       # hạ tầng dùng chung, KHÔNG chứa nghiệp vụ
│   │   ├── config.py               # settings, giới hạn chi tiêu, rate limit
│   │   ├── db.py                   # engine, session
│   │   ├── security.py             # tài khoản thử cho bàn điều tra, API key đối tác
│   │   ├── rate_limit.py           # giới hạn lượt mỗi IP
│   │   ├── errors.py
│   │   ├── events.py               # event bus nội bộ (CaseConfirmed, EvidenceDeleted...)
│   │   └── logging.py
│   │
│   ├── platform/                   # adapter ra bên ngoài, thay được mà không đụng feature
│   │   ├── llm/
│   │   │   ├── client.py           # bọc nhà cung cấp model
│   │   │   └── schemas.py          # JSON schema đầu ra có kiểm tra
│   │   ├── storage/                # kho file ảnh/PDF (local hoặc S3)
│   │   ├── pdf/
│   │   │   └── renderer.py         # HTML → PDF, font tiếng Việt
│   │   └── scheduler/
│   │       └── jobs.py             # bảng công việc hẹn giờ
│   │
│   ├── agent/                      # lõi AI, dùng chung cho nhiều feature
│   │   ├── orchestrator.py         # vòng lặp tool-calling tự viết
│   │   ├── tool_registry.py        # công cụ mà feature đăng ký cho agent
│   │   ├── policy_guard.py         # phân quyền, khớp số liệu, chặn hành động ra ngoài
│   │   ├── prompts/                # prompt theo tác vụ
│   │   └── trace.py                # nhật ký agent từng bước (màn "Đang xử lý")
│   │
│   └── features/                   # MỖI THƯ MỤC = MỘT LÁT CẮT DỌC
│       │
│       │   # ===== Phần A: agent đi cùng vụ việc =====
│       ├── cases/                  # aggregate gốc: vụ việc, trạng thái, chế độ người thân (F-14)
│       │   ├── router.py           # /case/new, /case/:id
│       │   ├── schemas.py
│       │   ├── models.py           # Case, CaseStatus, HelperInfo
│       │   ├── repo.py
│       │   ├── service.py
│       │   ├── pipeline.py         # điều phối: upload → extract → validate → follow-up → confirm
│       │   ├── api.py              # giao diện công khai cho feature khác gọi
│       │   └── tests/
│       │
│       ├── emergency_checklist/    # F-01: tĩnh, không gọi AI, hiện < 1s
│       │   ├── router.py
│       │   ├── checklist.py        # dữ liệu checklist theo tình huống
│       │   └── tests/
│       │
│       ├── evidence/               # F-02: tải chứng cứ, kiểm tra file
│       │   ├── router.py
│       │   ├── schemas.py
│       │   ├── models.py           # Evidence (ảnh, văn bản dán)
│       │   ├── repo.py
│       │   ├── service.py          # PNG/JPG, ≤10 ảnh, ≤5MB, phát hiện ảnh trùng
│       │   └── tests/
│       │
│       ├── extraction/             # F-03: đọc ảnh cách ly + xác nhận trường
│       │   ├── router.py           # /case/:id/review, xác nhận/sửa trường
│       │   ├── schemas.py          # schema JSON của bộ đọc
│       │   ├── models.py           # ExtractedField (giá trị, độ chắc chắn, trạng thái xác nhận)
│       │   ├── repo.py
│       │   ├── isolated_reader.py  # model vision KHÔNG có công cụ
│       │   ├── sanitizer.py        # lọc đầu ra reader trước khi sang agent
│       │   ├── service.py
│       │   └── tests/
│       │
│       ├── followup/               # F-04: hỏi bù tối đa 3 câu, có lý do
│       │   ├── router.py
│       │   ├── schemas.py
│       │   ├── models.py           # Question, Answer
│       │   ├── gap_detector.py     # code bắt trường thiếu, mâu thuẫn
│       │   ├── service.py          # agent chỉ diễn đạt câu hỏi
│       │   └── tests/
│       │
│       ├── timeline/               # F-05: dòng thời gian + tính thiệt hại bằng code
│       │   ├── router.py
│       │   ├── schemas.py
│       │   ├── calculator.py       # Python thuần: 6.700.000 - 260.000 = 6.440.000
│       │   ├── service.py
│       │   └── tests/              # đúng 100% trên ca mẫu
│       │
│       ├── documents/              # F-06: hồ sơ PDF
│       │   ├── router.py           # /case/:id/docs
│       │   ├── schemas.py
│       │   ├── models.py           # GeneratedDocument
│       │   ├── service.py          # lấy trường ĐÃ xác nhận
│       │   ├── templates/
│       │   │   ├── tra_soat.html   # mỗi ngân hàng một đơn
│       │   │   ├── tuong_trinh.html
│       │   │   └── danh_muc_chung_cu.html
│       │   └── tests/
│       │
│       ├── action_plan/            # F-07: kế hoạch xử lý, tự cập nhật
│       │   ├── router.py           # /case/:id/plan
│       │   ├── schemas.py
│       │   ├── models.py           # ActionItem, hạn, trạng thái
│       │   ├── rules.py            # luật việc cần làm theo tình huống
│       │   ├── service.py
│       │   └── tests/
│       │
│       ├── scam_guard/             # F-08: chặn lừa lần hai, "chuyển nhầm"
│       │   ├── router.py           # /check
│       │   ├── schemas.py
│       │   ├── rules.py            # luật: phí rút tiền, dịch vụ thu hồi, hoàn sang TK khác
│       │   ├── service.py
│       │   ├── playbooks/          # hướng dẫn hoàn tiền đúng cách (US-08)
│       │   └── tests/              # chạy trên bộ ca thử
│       │
│       ├── privacy/                # F-09: đồng ý, xóa dữ liệu, tự xóa sau 24h
│       │   ├── router.py
│       │   ├── models.py           # Consent
│       │   ├── service.py          # xóa file + bản ghi
│       │   ├── jobs.py             # job tự xóa, đăng ký vào scheduler
│       │   └── tests/
│       │
│       │   # ===== Phần B: bàn điều tra =====
│       ├── triage_queue/           # F-10: hàng đợi ưu tiên
│       │   ├── router.py           # /console
│       │   ├── schemas.py
│       │   ├── scoring.py          # điểm khẩn (mục 9)
│       │   ├── masking.py          # che bớt dữ liệu cá nhân
│       │   ├── service.py
│       │   └── tests/
│       │
│       ├── link_graph/             # F-11: đồ thị + gom cụm
│       │   ├── router.py
│       │   ├── schemas.py
│       │   ├── models.py           # Cluster, ClusterMember, trạng thái duyệt
│       │   ├── repo.py
│       │   ├── builder.py          # networkx: nối qua TK, SĐT, link
│       │   ├── service.py          # nhân viên duyệt mới công bố
│       │   └── tests/
│       │
│       ├── cluster_brief/          # F-12: tóm tắt cụm, soạn đề nghị phối hợp
│       │   ├── router.py
│       │   ├── schemas.py
│       │   ├── service.py          # số liệu lấy từ code, agent chỉ viết lời
│       │   ├── templates/
│       │   └── tests/
│       │
│       │   # ===== Phần C: API kiểm tra trước khi chuyển =====
│       ├── account_risk/           # F-13: API kiểm tra + khiếu nại (US-16)
│       │   ├── router.py           # POST /v1/check-account, /wallet-demo
│       │   ├── schemas.py
│       │   ├── models.py           # FlaggedAccount, Appeal
│       │   ├── repo.py
│       │   ├── service.py          # < 500ms, trả mức rủi ro + lý do
│       │   ├── appeal.py           # khiếu nại tài khoản bị gắn nhầm
│       │   └── tests/
│       │
│       └── mcp_server/             # F-15: bọc account_risk thành công cụ MCP
│           ├── server.py           # MCP SDK, 2 công cụ
│           ├── tools.py
│           └── tests/
│
├── eval/                           # bộ đánh giá, tách khỏi app
│   ├── cases/                      # 30 ca, ca chị Lan
│   ├── attacks/                    # ảnh chứa lệnh ẩn (prompt injection)
│   ├── synthetic_200/              # 200 vụ giả lập để thử gom cụm
│   └── run_eval.py
│
├── seed/                           # dữ liệu mẫu cho giám khảo
│   ├── demo_cases.py
│   └── demo_accounts.py
│
└── tests/                          # test tích hợp xuyên feature
    └── e2e_lan_case.py
```
---

## Rule

**Quy tắc để vertical slice không biến thành đống rối**

1. Feature không import ruột của feature khác. Chỉ được gọi api.py hoặc nghe event từ core/events.py. Ví dụ timeline cần trường đã xác nhận thì gọi extraction.api.get_confirmed_fields(case_id), không đọc thẳng bảng của extraction.
2. core/ và platform/ không import features/. Phụ thuộc chỉ đi một chiều: features → agent → platform → core.
3. Cách ly bộ đọc (nguyên tắc quan trọng nhất của đặc tả) được khóa bằng cấu trúc.
extraction/isolated_reader.py chỉ nhận ảnh và trả JSON theo schema, không import tool_registry.
Chỉ sanitizer.py mới đưa dữ liệu từ reader sang agent, nên agent không bao giờ thấy chữ thô trong ảnh.
4. Tiền chỉ do code tính. timeline/calculator.py và cluster_brief lấy số từ dữ liệu, agent chỉ viết lời. policy_guard.py đối chiếu số trong văn bản agent sinh với dữ liệu gốc.
5. cases/pipeline.py là nơi duy nhất biết thứ tự luồng (tải ảnh → đọc → kiểm tra → hỏi bù → xác nhận → dòng thời gian → hồ sơ và vụ liên quan). Các feature khác không cần biết thứ tự này.
6. Mỗi feature đăng ký công cụ cho agent qua tool_registry. Thêm công cụ mới không phải sửa orchestrator.py.

---

Thứ tự dựng khung hôm nay (theo mức "Phải có" trước): core → cases → emergency_checklist → evidence + privacy → extraction → timeline → followup → documents → action_plan → scam_guard. 

Các feature mức "Nên có" và "Có thì tốt" (triage_queue, link_graph, cluster_brief, account_risk, mcp_server) chỉ tạo thư mục rỗng cùng router.py trả 501, để có thể cắt mà không vỡ cấu trúc.