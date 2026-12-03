import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.body_limit import BodyLimitRule, RequestBodyLimitMiddleware
from app.core.config import get_settings
from app.core.db import close_database, get_db_session, get_session_maker
from app.core.db_errors import database_connection_boundary
from app.core.exception_handlers import register_exception_handlers
from app.core.exceptions import AppException, ErrorCode
from app.core.health import check_database
from app.core.http_headers import SecurityHeadersMiddleware
from app.core.logging import configure_logging
from app.core.request_id import REQUEST_ID_HEADER, RequestIdMiddleware
from app.core.responses import ApiResponse, success_response
from app.features.casework.web.dependencies import get_case_deletion_observer
from app.features.casework.web.router import router as casework_router
from app.features.investigation.web.router import router as investigation_router
from app.features.risk_registry.web.router import router as risk_registry_router
from app.features.safety.router import router as safety_router
from app.platform.llm.runner import close_model_executor
from app.platform.storage.delivery import router as file_delivery_router
from app.worker import reconcile_deleted_entity_support

API_PREFIX = "/api/v1"
CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
CORS_REQUEST_HEADERS = ["Authorization", "Content-Type", "Idempotency-Key", "If-Match", REQUEST_ID_HEADER]
CORS_EXPOSED_HEADERS = [REQUEST_ID_HEADER, "ETag", "Retry-After"]
DEFAULT_BODY_LIMIT_BYTES = 256 * 1024
TEXT_EVIDENCE_BODY_LIMIT_BYTES = 110 * 1024
IMAGE_UPLOAD_BODY_LIMIT_BYTES = 52 * 1024 * 1024
SCAM_CHECK_IMAGE_BODY_LIMIT_BYTES = 5 * 1024 * 1024 + 512 * 1024
BODY_LIMIT_RULES = (
    BodyLimitRule(
        methods=frozenset({"POST"}),
        path=re.compile(rf"{API_PREFIX}/cases/[^/]+/evidence/text"),
        limit_bytes=TEXT_EVIDENCE_BODY_LIMIT_BYTES,
    ),
    BodyLimitRule(
        methods=frozenset({"POST"}),
        path=re.compile(rf"{API_PREFIX}/cases/[^/]+/evidence/images"),
        limit_bytes=IMAGE_UPLOAD_BODY_LIMIT_BYTES,
    ),
    BodyLimitRule(
        methods=frozenset({"POST"}),
        path=re.compile(rf"{API_PREFIX}/scam-checks/image"),
        limit_bytes=SCAM_CHECK_IMAGE_BODY_LIMIT_BYTES,
    ),
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    yield
    close_model_executor()
    await close_database()


async def provide_db_session() -> AsyncIterator[AsyncSession]:
    try:
        session_maker = get_session_maker()
    except RuntimeError as exc:
        raise AppException(ErrorCode.DATABASE_UNAVAILABLE) from exc
    async with database_connection_boundary(), session_maker() as session:
        yield session


async def observe_case_deletion(affected_entity_ids: tuple[UUID, ...]) -> None:
    await reconcile_deleted_entity_support(affected_entity_ids)


def provide_case_deletion_observer() -> Callable[[tuple[UUID, ...]], Awaitable[None]]:
    return observe_case_deletion


def install_edge_middleware(application: FastAPI, cors_origins: list[str]) -> None:
    stack = RequestBodyLimitMiddleware(
        application.middleware_stack or application.build_middleware_stack(),
        DEFAULT_BODY_LIMIT_BYTES,
        BODY_LIMIT_RULES,
    )
    if cors_origins:
        stack = CORSMiddleware(
            stack,
            allow_origins=cors_origins,
            allow_credentials=False,
            allow_methods=CORS_METHODS,
            allow_headers=CORS_REQUEST_HEADERS,
            expose_headers=CORS_EXPOSED_HEADERS,
        )
    application.middleware_stack = RequestIdMiddleware(SecurityHeadersMiddleware(stack))


def register_routes(application: FastAPI) -> None:
    for router in (safety_router, casework_router, investigation_router, risk_registry_router, file_delivery_router):
        application.include_router(router, prefix=API_PREFIX)

    @application.get("/", response_model=ApiResponse[dict[str, str]])
    async def read_root(request: Request) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"service": "gio-vang", "status": "ok"})

    @application.get("/health/live", response_model=ApiResponse[dict[str, str]])
    async def check_liveness(request: Request) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"status": "alive"})

    @application.get("/health/ready", response_model=ApiResponse[dict[str, str]])
    async def check_readiness(
        request: Request,
        db: Annotated[AsyncSession, Depends(get_db_session)],
    ) -> ApiResponse[dict[str, str]]:
        return success_response(request, await check_database(db))


def create_app() -> FastAPI:
    application = FastAPI(
        title="Giờ Vàng API",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    application.dependency_overrides[get_db_session] = provide_db_session
    application.dependency_overrides[get_case_deletion_observer] = provide_case_deletion_observer
    register_routes(application)
    register_exception_handlers(application)
    install_edge_middleware(application, get_settings().cors_allowed_origins)
    return application


app = create_app()
