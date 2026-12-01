from fastapi import FastAPI, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.core.db import get_db_session

app = FastAPI()

@app.get("/")
def read_root():
    return {"Hello": "World"}

@app.get("/health/db")
async def check_db_connection(db: AsyncSession = Depends(get_db_session)):
    try:
        result = await db.execute(text("SELECT 1 AS ok, current_database() AS db_name"))
        row = result.mappings().one()
        return {"status": "connected", "data": dict(row)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"DB connection failed: {str(e)}")