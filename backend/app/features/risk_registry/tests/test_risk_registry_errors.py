from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import AppException, ErrorCode
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.tests.fakes import World, build_world
from app.features.risk_registry.tests.support import (
    NORMALIZED_ACCOUNT,
    PARTNER_KEY,
    approved_account_world,
    assert_envelope,
    build_client,
    build_test_settings,
    check_account,
    error_code,
    reference_for,
    submit_appeal,
)

SECRET_TEXT = "provider-secret-stack-trace SELECT * FROM risk_flags password=hunter2"


def client_for(world: World):
    return build_client(world, build_test_settings())


def failing_scope(error: BaseException):
    @asynccontextmanager
    async def scope() -> Any:
        raise error
        yield

    return lambda: scope()


def with_scope(world: World, error: BaseException) -> Runtime:
    return Runtime(
        transaction=failing_scope(error),
        support=world.support,
        fingerprint=world.runtime.fingerprint,
        now=world.clock,
    )


def assert_generic_failure(response: Any, status: int, code: str) -> None:
    body = assert_envelope(response)
    assert response.status_code == status
    assert body["error"]["code"] == code
    assert body["error"]["details"] == []
    assert "hunter2" not in response.text and "risk_flags" not in response.text and "Traceback" not in response.text


def test_unexpected_casework_failure_returns_internal_error_envelope() -> None:
    world, _, _ = approved_account_world()
    world.support.fail = RuntimeError(SECRET_TEXT)
    response = check_account(client_for(world))
    assert_generic_failure(response, 500, ErrorCode.INTERNAL_SERVER_ERROR.value)


def test_casework_app_exception_keeps_its_own_code() -> None:
    world, _, _ = approved_account_world()
    world.support.fail = AppException(ErrorCode.DATABASE_UNAVAILABLE)
    response = check_account(client_for(world))
    assert_generic_failure(response, 503, ErrorCode.DATABASE_UNAVAILABLE.value)


def test_unexpected_database_failure_during_check_is_a_generic_500(caplog: pytest.LogCaptureFixture) -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    client.app.dependency_overrides.clear()
    from app.core.rate_limit import RateLimiter, get_rate_limiter
    from app.core.security import CredentialRegistry, get_credential_registry
    from app.features.risk_registry.web.dependencies import get_runtime

    settings = build_test_settings()
    registry = CredentialRegistry(settings.staff_credentials, settings.partner_credentials)
    limiter = RateLimiter()
    client.app.dependency_overrides[get_credential_registry] = lambda: registry
    client.app.dependency_overrides[get_rate_limiter] = lambda: limiter
    client.app.dependency_overrides[get_runtime] = lambda: with_scope(world, RuntimeError(SECRET_TEXT))
    with caplog.at_level("DEBUG"):
        response = check_account(client)
    assert_generic_failure(response, 500, ErrorCode.INTERNAL_SERVER_ERROR.value)
    assert "hunter2" not in caplog.text
    assert NORMALIZED_ACCOUNT.split(":")[1] not in caplog.text
    assert response.headers["X-Request-ID"] == response.json()["meta"]["request_id"]


def test_adapter_mapped_database_error_is_503_envelope() -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    from app.features.risk_registry.web.dependencies import get_runtime

    client.app.dependency_overrides[get_runtime] = lambda: with_scope(
        world, AppException(ErrorCode.DATABASE_UNAVAILABLE)
    )
    assert_generic_failure(check_account(client), 503, ErrorCode.DATABASE_UNAVAILABLE.value)


def test_unexpected_failure_while_storing_an_appeal_is_a_generic_500() -> None:
    world, _, flag = approved_account_world()
    client = build_client(world, build_test_settings(), runtime=with_scope(world, SQLAlchemyError(SECRET_TEXT)))
    response = submit_appeal(client, reference_for(world, flag))
    assert_generic_failure(response, 500, ErrorCode.INTERNAL_SERVER_ERROR.value)
    assert world.store.state.appeals == {}


def test_missing_server_secrets_surface_as_service_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    world, _, _ = approved_account_world()
    no_secrets = build_test_settings().model_copy(update={"entity_fingerprint_secret": None})
    monkeypatch.setattr("app.core.security.get_settings", lambda: no_secrets)
    response = check_account(client_for(world))
    assert_generic_failure(response, 503, ErrorCode.SERVICE_UNAVAILABLE.value)


def test_missing_signing_secret_never_leaks_a_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    no_signing = build_test_settings().model_copy(update={"signing_secret": None})
    monkeypatch.setattr("app.core.security.get_settings", lambda: no_signing)
    response = check_account(client)
    assert_generic_failure(response, 503, ErrorCode.SERVICE_UNAVAILABLE.value)
    assert PARTNER_KEY not in response.text


def test_every_error_shape_uses_the_single_envelope() -> None:
    world = build_world()
    client = client_for(world)
    for response in (
        check_account(client, key=None),
        check_account(client, "1", "X"),
        client.post("/api/v1/risk-checks/accounts", content=b"{", headers={"X-API-Key": PARTNER_KEY}),
        client.get("/api/v1/appeals"),
        client.post("/api/v1/unknown"),
    ):
        assert_envelope(response)
        assert error_code(response)
