from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import close_database, get_db_session
from app.core.exception_handlers import register_exception_handlers
from app.core.health import check_database
from app.core.request_id import request_id_middleware
from app.core.responses import ApiResponse, success_response


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_database()


def create_app() -> FastAPI:
    application = FastAPI(
        title="Giờ Vàng API",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    application.middleware("http")(request_id_middleware)

    @application.get("/", response_model=ApiResponse[dict[str, str]])
    async def read_root(request: Request) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"service": "gio-vang", "status": "ok"})

    @application.get("/health/live", response_model=ApiResponse[dict[str, str]])
    async def check_liveness(request: Request) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"status": "alive"})

    @application.get("/health/ready", response_model=ApiResponse[dict[str, str]])
    async def check_readiness(
        request: Request,
        db: AsyncSession = Depends(get_db_session),
    ) -> ApiResponse[dict[str, str]]:
        return success_response(request, await check_database(db))

    register_exception_handlers(application)
    return application


app = create_app()
