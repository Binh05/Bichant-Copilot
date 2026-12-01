# Kết nối Supabase PostgreSQL

## 1. Cấu hình `.env`

Copy `.env.example` thành `.env`, sau đó điền mật khẩu database Supabase:

```powershell
Copy-Item .env.example .env
```

Mật khẩu được đọc từ `DATABASE_PASSWORD` và tự động URL-encode khi tạo SQLAlchemy URL. Vì vậy không cần tự ghép password vào URL.

Thông tin pooler hiện tại:

- Host: `aws-1-ap-southeast-1.pooler.supabase.com`
- Port: `6543`
- Database: `postgres`
- User: `postgres.upgigifazoboeptkhylq`
- Scheme cho SQLAlchemy async: `postgresql+asyncpg`

Nếu dùng `DATABASE_URL`, URL phải dùng scheme `postgresql+asyncpg://`. Password trong URL phải được percent-encode.

## 2. Cài dependency

```powershell
uv sync
```

## 3. Khởi tạo schema 12 bảng

Sau khi điền mật khẩu:

```powershell
uv run python scripts/init_db.py
```

Script chạy `alembic/schema.sql` qua kết nối SSL `require`. Schema có `CREATE TABLE` và index idempotent chưa được bật, nên chỉ chạy lần đầu trên database rỗng hoặc dùng migration có kiểm soát.

## 4. Chạy API

```powershell
uv run uvicorn app.main:app --reload
```

Ứng dụng chỉ mở kết nối khi code gọi `get_db_session()`. Vì vậy có thể import app khi `.env` còn placeholder, nhưng endpoint sử dụng DB sẽ báo lỗi cấu hình cho đến khi điền mật khẩu.

## Bảo mật

- `.env` đã được thêm vào `.gitignore`.
- Không commit mật khẩu hoặc connection string có mật khẩu.
- Không gửi pooler password qua log, response API hoặc exception message.
- Pooler port `6543` phù hợp cho runtime. Nếu sau này chạy Alembic migration chính thức, dùng direct database connection của Supabase nếu dashboard cung cấp, vì migration cần kết nối ổn định và session lâu dài.
