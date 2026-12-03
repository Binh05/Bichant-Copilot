from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.db import get_db_session
from app.core.db_errors import is_database_connection_failure
from app.core.exception_handlers import register_exception_handlers
from app.core.request_id import RequestIdMiddleware
from app.core.responses import ApiResponse, success_response
from app.main import provide_db_session

DbSession = Annotated[AsyncSession, Depends(get_db_session)]
HOST_SECRET = "db-internal-host.example.invalid"


def refusing_engine_sessions() -> async_sessionmaker[AsyncSession]:
    async def refuse_connection() -> object:
        raise ConnectionRefusedError(f"connect to {HOST_SECRET}:5432 refused")

    engine = create_async_engine("postgresql+asyncpg://", async_creator=refuse_connection)
    return async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr("app.main.get_session_maker", refusing_engine_sessions)
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    app.dependency_overrides[get_db_session] = provide_db_session

    @app.get("/query", response_model=ApiResponse[dict[str, int]])
    async def query(request: Request, db: DbSession) -> ApiResponse[dict[str, int]]:
        await db.execute(text("SELECT 1"))
        return success_response(request, {"value": 1})

    @app.get("/transaction", response_model=ApiResponse[dict[str, int]])
    async def transaction(request: Request, db: DbSession) -> ApiResponse[dict[str, int]]:
        async with db.begin():
            await db.execute(text("SELECT 1"))
        return success_response(request, {"value": 1})

    @app.get("/unrelated-os-error", response_model=ApiResponse[dict[str, int]])
    async def unrelated(request: Request, db: DbSession) -> ApiResponse[dict[str, int]]:
        Path("missing-directory-for-test/never-created.bin").read_bytes()
        return success_response(request, {"value": 1})

    @app.get("/unrelated-timeout", response_model=ApiResponse[dict[str, int]])
    async def unrelated_timeout(
        request: Request,
        db: DbSession,
    ) -> ApiResponse[dict[str, int]]:
        raise TimeoutError("model provider timed out")

    register_exception_handlers(app)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.mark.parametrize("path", ["/query", "/transaction"])
def test_connection_oserror_becomes_database_unavailable_envelope(client: TestClient, path: str) -> None:
    response = client.get(path)

    body = response.json()
    assert response.status_code == 503
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert body["error"]["details"] == []
    assert response.headers["x-request-id"] == body["meta"]["request_id"]
    assert response.headers["content-type"] == "application/json"
    assert HOST_SECRET not in response.text


@pytest.mark.parametrize("path", ["/unrelated-os-error", "/unrelated-timeout"])
def test_oserror_raised_outside_the_database_driver_stays_a_generic_500(client: TestClient, path: str) -> None:
    response = client.get(path)

    body = response.json()
    assert response.status_code == 500
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "never-created" not in response.text
    assert "model provider" not in response.text


def test_failure_classifier_requires_both_oserror_type_and_driver_frames() -> None:
    assert not is_database_connection_failure(ConnectionRefusedError("no traceback"))
    assert not is_database_connection_failure(ValueError("not an os error"))
    try:
        Path("missing-directory-for-test/never-created.bin").read_bytes()
    except OSError as exc:
        assert not is_database_connection_failure(exc)


def test_unconfigured_database_is_reported_as_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def not_configured() -> object:
        raise RuntimeError("DATABASE_HOST is not configured")

    monkeypatch.setattr("app.main.get_session_maker", not_configured)
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    app.dependency_overrides[get_db_session] = provide_db_session

    @app.get("/query", response_model=ApiResponse[dict[str, int]])
    async def query(request: Request, db: DbSession) -> ApiResponse[dict[str, int]]:
        return success_response(request, {"value": 1})

    register_exception_handlers(app)

    response = TestClient(app, raise_server_exceptions=False).get("/query")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "DATABASE_HOST" not in response.text
