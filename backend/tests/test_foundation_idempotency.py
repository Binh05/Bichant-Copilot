import asyncio
import os
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.exception_handlers import register_exception_handlers
from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency import (
    claim_idempotency,
    hash_idempotency_scope,
    hash_request_payload,
    parse_idempotency_key,
    purge_expired_idempotency,
    record_idempotent_response,
    require_idempotency_key,
)
from app.core.request_id import RequestIdMiddleware


class FakeSession:
    def __init__(self) -> None:
        self.rows: dict[bytes, SimpleNamespace] = {}
        self.fail = False

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        if self.fail:
            raise SQLAlchemyError("connection details leaked")
        sql = str(statement)
        params = params or {}
        if "pg_advisory_xact_lock" in sql or sql.startswith("DELETE FROM idempotency_keys WHERE scope_hash"):
            return SimpleNamespace(first=lambda: None, rowcount=0)
        if sql.startswith("SELECT request_hash"):
            row = self.rows.get(params["scope_hash"])
            return SimpleNamespace(first=lambda: row)
        if sql.startswith("INSERT INTO idempotency_keys"):
            self.rows[params["scope_hash"]] = SimpleNamespace(
                request_hash=params["request_hash"],
                response_status=params["response_status"],
                response_body=params["response_body"],
            )
            return SimpleNamespace(rowcount=1)
        if sql.startswith("DELETE FROM idempotency_keys WHERE expires_at"):
            return SimpleNamespace(rowcount=2)
        raise AssertionError(sql)


def claim(session: FakeSession, payload: Any, key: str = "key-12345678") -> Any:
    return asyncio.run(
        claim_idempotency(
            session,  # type: ignore[arg-type]
            principal="anonymous",
            method="post",
            path="/api/v1/cases",
            key=key,
            payload=payload,
        )
    )


def test_parse_key_accepts_safe_values_and_rejects_others() -> None:
    assert parse_idempotency_key(None) is None
    assert parse_idempotency_key("abc-12345_xyz.9:") == "abc-12345_xyz.9:"
    for invalid in ("short", "x" * 129, "has space 123", "ünicode-12345", "a/b/c/d/e/f/g"):
        with pytest.raises(AppException) as captured:
            parse_idempotency_key(invalid)
        assert captured.value.code == ErrorCode.INVALID_REQUEST
        assert invalid not in str(captured.value.details)


def test_header_dependencies_return_validation_envelope() -> None:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.post("/needs-key")
    async def needs_key(key: str = Depends(require_idempotency_key)) -> dict[str, str]:
        return {"key": key}

    register_exception_handlers(app)
    client = TestClient(app)
    missing = client.post("/needs-key")
    malformed = client.post("/needs-key", headers={"Idempotency-Key": "bad key"})
    assert missing.status_code == 400
    assert missing.json()["error"]["details"][0]["field"] == "Idempotency-Key"
    assert malformed.status_code == 400
    assert malformed.json()["success"] is False


def test_scope_and_request_hashes_are_stable_and_separated() -> None:
    first = hash_idempotency_scope("anonymous", "post", "/p", "key-12345678")
    assert first == hash_idempotency_scope("anonymous", "POST", "/p", "key-12345678")
    assert first != hash_idempotency_scope("other", "POST", "/p", "key-12345678")
    assert first != hash_idempotency_scope("anonymous", "POST", "/q", "key-12345678")
    assert hash_request_payload({"a": 1, "b": 2}) == hash_request_payload({"b": 2, "a": 1})
    assert hash_request_payload({"a": 1}) != hash_request_payload({"a": 2})


def test_first_request_is_claimed_then_replayed_with_stored_response(
    foundation_settings: Settings,
) -> None:
    session = FakeSession()
    first = claim(session, {"consent": True})
    assert first.replay is None
    asyncio.run(
        record_idempotent_response(session, first, 201, {"data": {"id": "1"}})  # type: ignore[arg-type]
    )
    second = claim(session, {"consent": True})
    assert second.replay is not None
    assert second.replay.status_code == 201
    assert second.replay.body == {"data": {"id": "1"}}


def test_same_key_with_different_payload_is_rejected(foundation_settings: Settings) -> None:
    session = FakeSession()
    first = claim(session, {"consent": True})
    asyncio.run(record_idempotent_response(session, first, 201, {}))  # type: ignore[arg-type]
    with pytest.raises(AppException) as captured:
        claim(session, {"consent": False})
    assert captured.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED
    assert captured.value.status_code == 409


def test_database_failures_map_to_standard_exception(foundation_settings: Settings) -> None:
    session = FakeSession()
    session.fail = True
    with pytest.raises(AppException) as claim_error:
        claim(session, {})
    with pytest.raises(AppException) as purge_error:
        asyncio.run(purge_expired_idempotency(session))  # type: ignore[arg-type]
    assert claim_error.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert purge_error.value.code == ErrorCode.DATABASE_UNAVAILABLE
    assert "leaked" not in claim_error.value.message


def test_purge_returns_deleted_count(foundation_settings: Settings) -> None:
    assert asyncio.run(purge_expired_idempotency(FakeSession())) == 2  # type: ignore[arg-type]


DATABASE_TEST_URL = os.environ.get("FOUNDATION_TEST_DATABASE_URL")


@pytest.mark.skipif(DATABASE_TEST_URL is None, reason="FOUNDATION_TEST_DATABASE_URL is not set")
def test_idempotency_against_real_postgres(foundation_settings: Settings) -> None:
    async def scenario() -> None:
        assert DATABASE_TEST_URL is not None
        engine = create_async_engine(
            DATABASE_TEST_URL.replace("postgresql://", "postgresql+asyncpg://", 1),
            connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0},
        )
        maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        try:
            async with maker() as session, session.begin():
                first = await claim_idempotency(
                    session, principal="p", method="POST", path="/x", key="real-key-1234", payload={"a": 1}
                )
                assert first.replay is None
                await record_idempotent_response(session, first, 201, {"data": {"id": "1"}})
            async with maker() as session, session.begin():
                again = await claim_idempotency(
                    session, principal="p", method="POST", path="/x", key="real-key-1234", payload={"a": 1}
                )
                assert again.replay is not None
                assert again.replay.status_code == 201
                assert again.replay.body == {"data": {"id": "1"}}
            async with maker() as session, session.begin():
                with pytest.raises(AppException) as captured:
                    await claim_idempotency(
                        session, principal="p", method="POST", path="/x", key="real-key-1234", payload={"a": 2}
                    )
                assert captured.value.code == ErrorCode.IDEMPOTENCY_KEY_REUSED
            async with maker() as session, session.begin():
                assert await purge_expired_idempotency(session) == 0
        finally:
            await engine.dispose()

    asyncio.run(scenario())
