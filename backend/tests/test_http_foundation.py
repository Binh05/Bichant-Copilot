import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, field_validator
from sqlalchemy.exc import SQLAlchemyError

from app.core.exception_handlers import register_exception_handlers
from app.core.exceptions import AppException, ErrorCode
from app.core.health import check_database
from app.core.request_id import request_id_middleware
from app.core.responses import ApiResponse, success_response
from app.main import app as main_app


class SensitiveInput(BaseModel):
    account: str

    @field_validator("account")
    @classmethod
    def reject_account(cls, value: str) -> str:
        raise ValueError(f"bad account {value}")


def create_test_app() -> FastAPI:
    app = FastAPI()
    app.middleware("http")(request_id_middleware)

    @app.get("/success", response_model=ApiResponse[dict[str, str]])
    async def success(request: Request) -> ApiResponse[dict[str, str]]:
        return success_response(request, {"status": "ok"})

    @app.get("/app-error")
    async def app_error() -> None:
        raise AppException(code=ErrorCode.CASE_NOT_FOUND)

    @app.get("/validation/{value}")
    async def validation(request: Request, value: int) -> ApiResponse[dict[str, int]]:
        return success_response(request, {"value": value})

    @app.get("/http-error")
    async def http_error() -> None:
        raise HTTPException(status_code=403, detail="sensitive detail")

    @app.get("/auth-error")
    async def auth_error() -> None:
        raise HTTPException(
            status_code=401,
            detail="invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.get("/rate-error")
    async def rate_error() -> None:
        raise HTTPException(
            status_code=429,
            detail="too many requests",
            headers={"Retry-After": "30"},
        )

    @app.get("/http-server-error")
    async def http_server_error() -> None:
        raise HTTPException(status_code=500, detail="provider secret")

    @app.post("/sensitive-validation")
    async def sensitive_validation(payload: SensitiveInput) -> None:
        return None

    @app.get("/unexpected")
    async def unexpected() -> None:
        raise RuntimeError("database password leaked")

    @app.delete("/resource", response_model=ApiResponse[dict[str, bool]])
    async def delete_resource(request: Request) -> ApiResponse[dict[str, bool]]:
        return success_response(request, {"deleted": True})

    register_exception_handlers(app)
    return app


def assert_envelope(body: dict[str, object]) -> None:
    assert set(body) == {"success", "data", "error", "meta"}
    assert isinstance(body["meta"], dict)
    assert body["meta"]["request_id"]


def test_success_response_uses_shared_envelope_and_request_id() -> None:
    client = TestClient(create_test_app())
    response = client.get("/success", headers={"X-Request-ID": "request_12345678"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "request_12345678"
    assert response.json() == {
        "success": True,
        "data": {"status": "ok"},
        "error": None,
        "meta": {"request_id": "request_12345678"},
    }


def test_app_exception_uses_shared_error_envelope() -> None:
    client = TestClient(create_test_app())
    response = client.get("/app-error")
    body = response.json()

    assert response.status_code == 404
    assert_envelope(body)
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"] == {
        "code": "CASE_NOT_FOUND",
        "message": "Không tìm thấy vụ việc.",
        "details": [],
    }


def test_validation_error_uses_shared_error_envelope() -> None:
    client = TestClient(create_test_app())
    response = client.get("/validation/not-an-integer")
    body = response.json()

    assert response.status_code == 422
    assert_envelope(body)
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"][0]["field"] == "value"


def test_validation_error_does_not_echo_sensitive_input() -> None:
    client = TestClient(create_test_app())
    response = client.post(
        "/sensitive-validation",
        json={"account": "970412345678"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["message"] == "Giá trị không hợp lệ."
    assert "970412345678" not in response.text


def test_framework_http_error_does_not_expose_original_detail() -> None:
    client = TestClient(create_test_app())
    response = client.get("/http-error")
    body = response.json()

    assert response.status_code == 403
    assert_envelope(body)
    assert body["error"]["code"] == "INSUFFICIENT_SCOPE"
    assert "sensitive detail" not in response.text


def test_framework_method_error_uses_envelope_and_allow_header() -> None:
    client = TestClient(create_test_app())
    response = client.post("/success")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert response.headers["Allow"] == "GET"
    assert_envelope(response.json())


def test_framework_error_headers_are_preserved_from_allowlist() -> None:
    client = TestClient(create_test_app())

    auth_response = client.get("/auth-error")
    rate_response = client.get("/rate-error")

    assert auth_response.headers["WWW-Authenticate"] == "Bearer"
    assert rate_response.headers["Retry-After"] == "30"
    assert auth_response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert rate_response.json()["error"]["code"] == "RATE_LIMITED"


def test_framework_server_error_uses_internal_error_code() -> None:
    client = TestClient(create_test_app())
    response = client.get("/http-server-error")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "provider secret" not in response.text


def test_unhandled_exception_is_redacted(caplog: pytest.LogCaptureFixture) -> None:
    client = TestClient(create_test_app())
    with caplog.at_level(logging.ERROR, logger="app.errors"):
        response = client.get(
            "/unexpected",
            headers={"X-Request-ID": "request_12345678"},
        )
    body = response.json()

    assert response.status_code == 500
    assert_envelope(body)
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert body["meta"]["request_id"] == "request_12345678"
    assert response.headers["X-Request-ID"] == "request_12345678"
    assert "database password leaked" not in response.text
    assert "database password leaked" not in caplog.text
    assert caplog.records[-1].exception_type == "RuntimeError"
    assert caplog.records[-1].request_id == "request_12345678"


def test_database_health_maps_provider_error_to_standard_exception() -> None:
    session = SimpleNamespace(
        execute=AsyncMock(side_effect=SQLAlchemyError("database secret")),
    )

    with pytest.raises(AppException) as captured:
        asyncio.run(check_database(session))

    assert captured.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert captured.value.status_code == 503
    assert "database secret" not in captured.value.message


def test_main_app_root_uses_foundation() -> None:
    client = TestClient(main_app)
    response = client.get("/")
    live_response = client.get("/health/live")
    body = response.json()

    assert response.status_code == 200
    assert_envelope(body)
    assert body["data"] == {"service": "gio-vang", "status": "ok"}
    assert response.headers["X-Request-ID"] == body["meta"]["request_id"]
    assert live_response.status_code == 200
    assert live_response.json()["data"] == {"status": "alive"}


def test_delete_returns_envelope_instead_of_204() -> None:
    client = TestClient(create_test_app())
    response = client.delete("/resource")

    assert response.status_code == 200
    assert response.json()["data"] == {"deleted": True}
    assert_envelope(response.json())
