** Structure
```
bichant-copilot/
├── .github/
│   └── workflows/
│       └── deploy.yml           # CI/CD tự động build & deploy lên AWS EC2 khi push vào main
├── backend/                     # Python FastAPI (Gộp chung Backend + AI để chạy chung 1 process)
│   ├── app/
│   │   ├── main.py              # Entrypoint FastAPI + CORS + Lifespan
│   │   ├── core/                # [Bình] Config, DB connection, NVIDIA NIM client, VieNeu-TTS
│   │   ├── models/              # [Bình] SQLAlchemy models & Pydantic schemas (ApprovalTicket, Product, Order)
│   │   ├── tools/               # [Bình] Các hàm thao tác DB thật (check_stock, refund_order, get_tax_report)
│   │   ├── approval/            # [Bình] FSM duyệt lệnh (approval_fsm.py + executor.py)
│   │   ├── agents/              # [Phi] 100% logic não bộ AI nằm gọn ở đây
│   │   │   ├── router.py        # Bộ điều phối phân loại intent sang đúng Agent
│   │   │   ├── inventory.py     # Prompt + luật nghiệp vụ nhân viên Kho
│   │   │   ├── support.py       # Prompt + luật nghiệp vụ nhân viên CSKH
│   │   │   └── finance.py       # Prompt + luật nghiệp vụ nhân viên Kế toán/Thuế
│   │   ├── api/                 # [Bình] REST Endpoints (/chat, /approvals, /dashboard, /voice-briefing)
│   │   └── seed.py              # [Phi] Script tạo dữ liệu mẫu tạp hóa/cửa hàng để demo
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                    # [Tài] Next.js + Tailwind CSS
│   ├── src/
│   │   ├── app/                 # App Router (Dashboard chính, Lịch sử duyệt, Chat)
│   │   ├── components/          # ApprovalCard, AgentActivityFeed, RevenueWidget, VoicePlayer
│   │   └── lib/                 # API client gọi sang FastAPI + TypeScript interfaces
│   ├── Dockerfile
│   └── package.json
├── docker-compose.yml           # Chạy toàn bộ: Postgres + Backend + Frontend (Local & AWS dùng chung)
├── .env.example                 # Mẫu biến môi trường (DATABASE_URL, NVIDIA_API_KEY,...)
└── .cursorrules                 # File luật cứng để 3 người vibe code không làm nát kiến trúc
```
