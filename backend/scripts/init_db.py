import asyncio
import sys
from pathlib import Path

import asyncpg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import settings


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "alembic" / "schema.sql"


async def main() -> None:
    if not settings.database_password or settings.database_password == "YOUR_DATABASE_PASSWORD":
        raise RuntimeError(
            "DATABASE_PASSWORD is not configured. Set it in .env before initializing the database."
        )

    connection = await asyncpg.connect(
        host=settings.database_host,
        port=settings.database_port,
        database=settings.database_name,
        user=settings.database_user,
        password=settings.database_password,
        timeout=settings.database_pool_timeout,
        ssl="require",
    )
    try:
        await connection.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    finally:
        await connection.close()

    print("Database schema initialized successfully.")


if __name__ == "__main__":
    asyncio.run(main())
