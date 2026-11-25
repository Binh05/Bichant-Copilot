** Structure
```
bichant-copilot/
├── .github/workflows/deploy.yml
├── backend/
│   ├── app/
│   │   ├── main.py                    # Entrypoint: tạo app, CORS, lifespan, include router của từng module
│   │   │
│   │   ├── shared/                    # Hạ tầng dùng chung, KHÔNG chứa nghiệp vụ
│   │   │   ├── config.py              # Settings, đọc .env
│   │   │   ├── database.py            # Engine, session, Base
│   │   │   ├── llm.py                 # NVIDIA NIM client
│   │   │   ├── tts.py                 # VieNeu-TTS
│   │   │   ├── agent_base.py          # BaseAgent: vòng lặp gọi LLM + tool calling
│   │   │   └── action_registry.py     # Registry: module đăng ký handler cho lệnh cần duyệt
│   │   │
│   │   ├── modules/
│   │   │   ├── inventory/             # ── Slice KHO ──
│   │   │   │   ├── agent.py           # [Phi] Prompt + luật nghiệp vụ nhân viên Kho
│   │   │   │   ├── tools.py           # [Bình] check_stock, update_stock, low_stock_alert
│   │   │   │   ├── models.py          # [Bình] Product (SQLAlchemy)
│   │   │   │   ├── schemas.py         # [Bình] Pydantic request/response
│   │   │   │   ├── api.py             # [Bình] REST: /inventory/...
│   │   │   │   ├── actions.py         # Handler thực thi lệnh đã duyệt (vd: nhập/xuất kho lớn)
│   │   │   │   └── seed.py            # [Phi] Dữ liệu mẫu hàng hóa
│   │   │   │
│   │   │   ├── support/               # ── Slice CSKH ──
│   │   │   │   ├── agent.py           # [Phi] Prompt + luật CSKH
│   │   │   │   ├── tools.py           # [Bình] refund_order, lookup_customer, ...
│   │   │   │   ├── schemas.py
│   │   │   │   ├── api.py             # /support/...
│   │   │   │   ├── actions.py         # Handler: thực thi refund sau khi duyệt
│   │   │   │   └── seed.py
│   │   │   │
│   │   │   ├── finance/               # ── Slice KẾ TOÁN / THUẾ ──
│   │   │   │   ├── agent.py           # [Phi] Prompt + luật Kế toán/Thuế
│   │   │   │   ├── tools.py           # [Bình] get_tax_report, revenue_summary
│   │   │   │   ├── schemas.py
│   │   │   │   ├── api.py             # /finance/..., /dashboard/revenue
│   │   │   │   └── seed.py
│   │   │   │
│   │   │   ├── orders/                # ── Slice DỮ LIỆU ĐƠN HÀNG (không có agent) ──
│   │   │   │   ├── models.py          # Order, OrderItem
│   │   │   │   ├── queries.py         # Public API đọc dữ liệu cho support & finance dùng
│   │   │   │   └── seed.py
│   │   │   │
│   │   │   ├── approval/              # ── Slice DUYỆT LỆNH ──
│   │   │   │   ├── models.py          # ApprovalTicket
│   │   │   │   ├── fsm.py             # pending → approved/rejected → executed/failed
│   │   │   │   ├── executor.py        # Tra action_registry rồi chạy handler tương ứng
│   │   │   │   ├── schemas.py
│   │   │   │   └── api.py             # /approvals/...
│   │   │   │
│   │   │   ├── orchestrator/          # ── Slice ĐIỀU PHỐI CHAT ──
│   │   │   │   ├── intent_router.py   # [Phi] Phân loại intent → chọn agent
│   │   │   │   ├── schemas.py
│   │   │   │   └── api.py             # /chat
│   │   │   │
│   │   │   └── briefing/              # ── Slice BÁO CÁO GIỌNG NÓI ──
│   │   │       ├── service.py         # Tổng hợp số liệu + gọi TTS
│   │   │       └── api.py             # /voice-briefing, /dashboard
│   │   │
│   │   └── seed_all.py                # Gọi seed.py của từng module theo thứ tự
│   │
│   ├── tests/
│   │   ├── inventory/ support/ finance/ approval/ orchestrator/
│   ├── Dockerfile
│   └── requirements.txt
│
├── frontend/                          # Cũng chia theo feature
│   ├── src/
│   │   ├── app/                       # Chỉ chứa route, mỏng, import từ features
│   │   │   ├── page.tsx               # Dashboard
│   │   │   ├── approvals/page.tsx
│   │   │   └── chat/page.tsx
│   │   ├── features/
│   │   │   ├── approval/              # ApprovalCard, ApprovalList, api.ts, types.ts
│   │   │   ├── chat/                  # ChatBox, AgentActivityFeed, api.ts, types.ts
│   │   │   ├── dashboard/             # RevenueWidget, StockWidget, api.ts, types.ts
│   │   │   └── briefing/              # VoicePlayer, api.ts
│   │   └── shared/                    # http client, UI chung (Button, Card), utils
│   ├── Dockerfile
│   └── package.json
├── docker-compose.yml           # Chạy toàn bộ: Postgres + Backend + Frontend (Local & AWS dùng chung)
├── .env.example                 # Mẫu biến môi trường (DATABASE_URL, NVIDIA_API_KEY,...)
└── .cursorrules                 # File luật cứng để 3 người vibe code không làm nát kiến trúc
```
