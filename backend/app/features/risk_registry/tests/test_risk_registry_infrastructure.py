import asyncio
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.exceptions import AppException, ErrorCode
from app.features.risk_registry.domain.records import (
    Appeal,
    AppealStatus,
    FlagStatus,
    RiskFlag,
    RiskLevel,
)
from app.features.risk_registry.infrastructure.models.base import RiskRegistryBase
from app.features.risk_registry.infrastructure.repositories.appeals import (
    SqlAppealRepository,
)
from app.features.risk_registry.infrastructure.repositories.flags import (
    SqlFlagRepository,
    entity_lock_key,
)
from app.features.risk_registry.infrastructure.transaction_scope import (
    SqlTransactionScope,
)

NOW = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)
SCHEMA_SQL = Path(__file__).parents[4] / "alembic" / "schema.sql"


class StubResult:
    def __init__(self, first: Any = None) -> None:
        self._first = first

    def scalar_one_or_none(self) -> Any:
        return None

    def scalars(self) -> Iterator[Any]:
        return iter(())

    def first(self) -> Any:
        return self._first


class RecordingSession:
    def __init__(self, first: Any = None) -> None:
        self.statements: list[str] = []
        self.parameters: list[Any] = []
        self.first = first

    async def execute(self, statement: Any, parameters: Any = None) -> StubResult:
        compiled = statement.compile(dialect=postgresql.dialect())
        self.statements.append(" ".join(str(compiled).split()))
        self.parameters.append(parameters)
        return StubResult(self.first)


def flag_record() -> RiskFlag:
    return RiskFlag(
        id=uuid4(),
        entity_id=uuid4(),
        risk_level=RiskLevel.HIGH,
        reason_codes=("MULTIPLE_REPORTS",),
        supporting_case_count=2,
        status=FlagStatus.PENDING,
        approved_by=None,
        approved_at=None,
        expires_at=None,
        review_note=None,
        reviewed_by=None,
        reviewed_at=None,
        created_at=NOW,
        updated_at=NOW,
        version=1,
    )


def appeal_record() -> Appeal:
    return Appeal(
        id=uuid4(),
        risk_flag_id=uuid4(),
        receipt="GV-APL-ABCD2345",
        contact_email="a@b.co",
        statement="x" * 20,
        status=AppealStatus.OPEN,
        resolution_note=None,
        created_at=NOW,
        updated_at=NOW,
        resolved_at=None,
        version=1,
    )


def exercise(session: RecordingSession) -> None:
    flag = flag_record()
    appeal = appeal_record()

    async def scenario() -> None:
        flags = SqlFlagRepository(session)
        await flags.add(flag)
        await flags.get(flag.id, lock=True)
        await flags.get(flag.id, lock=False)
        await flags.lock_entity(flag.entity_id)
        await flags.active_for_entity(flag.entity_id, NOW)
        await flags.latest_public(flag.entity_id, NOW)
        await flags.approved_for_entities([flag.entity_id])
        await flags.approved_for_entities([])
        await flags.entity_ids_with_flags([flag.entity_id])
        await flags.list(FlagStatus.PENDING, RiskLevel.HIGH, 10, (NOW, flag.id))
        await flags.list(None, None, 10, None)
        appeals = SqlAppealRepository(session)
        await appeals.add(appeal)
        await appeals.get(appeal.id, lock=True)
        await appeals.list(AppealStatus.OPEN, 10, (NOW, appeal.id))
        await appeals.list(None, 10, None)

    asyncio.run(scenario())


def test_sql_never_touches_casework_tables() -> None:
    session = RecordingSession()
    exercise(session)
    assert session.statements
    for statement in session.statements:
        assert not re.search(r"\b(FROM|JOIN|INTO|UPDATE)\s+(entities|cases|case_entities|transactions)\b", statement), statement
        assert re.search(r"\b(risk_flags|appeals|pg_advisory_xact_lock)\b", statement), statement


def test_locking_and_ordering_statements() -> None:
    session = RecordingSession()
    exercise(session)
    joined = "\n".join(session.statements)
    assert joined.count("FOR UPDATE") == 3
    assert "pg_advisory_xact_lock" in joined
    assert "ORDER BY risk_flags.created_at DESC, risk_flags.id DESC" in joined
    assert "ORDER BY appeals.created_at, appeals.id" in joined
    public = next(statement for statement in session.statements if "risk_flags.status = " in statement and "approved_at DESC" in statement)
    assert "risk_flags.expires_at IS NULL OR risk_flags.expires_at >" in public
    assert "LIMIT" in public


def test_save_is_optimistic_and_returns_trigger_assigned_version() -> None:
    flag = flag_record()
    new_stamp = NOW + timedelta(minutes=1)
    session = RecordingSession(first=SimpleNamespace(version=2, updated_at=new_stamp))
    saved = asyncio.run(SqlFlagRepository(session).save(replace(flag, status=FlagStatus.REJECTED)))
    assert saved.version == 2 and saved.updated_at == new_stamp and saved.status is FlagStatus.REJECTED
    statement = session.statements[0]
    assert statement.startswith("UPDATE risk_flags SET")
    assert "risk_flags.version = " in statement and "RETURNING risk_flags.version, risk_flags.updated_at" in statement
    assert "risk_level" not in statement.split("WHERE")[0] and "reason_codes" not in statement.split("WHERE")[0]
    appeal_session = RecordingSession(first=SimpleNamespace(version=3, updated_at=new_stamp))
    appeal = asyncio.run(SqlAppealRepository(appeal_session).save(appeal_record()))
    assert appeal.version == 3
    assert "appeals.version = " in appeal_session.statements[0]


def test_save_without_matching_version_is_stale() -> None:
    for repository, record in ((SqlFlagRepository, flag_record()), (SqlAppealRepository, appeal_record())):
        with pytest.raises(AppException) as raised:
            asyncio.run(repository(RecordingSession(first=None)).save(record))
        assert raised.value.code is ErrorCode.STALE_RESOURCE


def test_entity_lock_key_is_stable_signed_64_bit() -> None:
    entity_id = uuid4()
    assert entity_lock_key(entity_id) == entity_lock_key(entity_id)
    for _ in range(200):
        assert -(2**63) <= entity_lock_key(uuid4()) < 2**63


def test_models_mirror_schema_sql_columns_and_own_only_two_tables() -> None:
    sql = SCHEMA_SQL.read_text(encoding="utf-8")
    declared: dict[str, set[str]] = {}
    for match in re.finditer(r"CREATE TABLE (\w+) \((.*?)\n\);", sql, re.DOTALL):
        declared[match.group(1)] = {
            found.group(1)
            for line in match.group(2).splitlines()
            if (
                found := re.match(
                    r"\s*([a-z_0-9]+)\s+(?:UUID|TEXT|BYTEA|JSONB|SMALLINT|INTEGER|BIGINT|BOOLEAN|TIMESTAMPTZ|NUMERIC)\b",
                    line,
                )
            )
        }
    tables = RiskRegistryBase.metadata.tables
    assert set(tables) == {"risk_flags", "appeals"}
    for name, table in tables.items():
        assert {column.name for column in table.columns} == declared[name], name
    assert {fk.target_fullname for fk in tables["appeals"].foreign_keys} == {"risk_flags.id"}
    assert not tables["risk_flags"].foreign_keys


class FakeBegin:
    def __init__(self, error_on: str | None) -> None:
        self.error_on = error_on

    async def __aenter__(self) -> None:
        if self.error_on == "enter":
            raise SQLAlchemyError("connect failed host=db.internal password=secret")

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if self.error_on == "exit" and exc is None:
            raise IntegrityError("INSERT", {"email": "owner@example.com"}, Exception("dup"))
        return False


class FakeSession:
    def __init__(self, error_on: str | None = None) -> None:
        self.error_on = error_on

    def begin(self) -> FakeBegin:
        return FakeBegin(self.error_on)


def scope_error(error_on: str | None, body: Any = None) -> AppException:
    async def scenario() -> None:
        async with SqlTransactionScope(FakeSession(error_on))():  # type: ignore[arg-type]
            if body is not None:
                raise body

    with pytest.raises(AppException) as raised:
        asyncio.run(scenario())
    return raised.value


def test_transaction_scope_maps_database_errors_without_leaking_details() -> None:
    for error_on in ("enter", "exit"):
        error = scope_error(error_on)
        assert error.code is ErrorCode.DATABASE_UNAVAILABLE and error.status_code == 503
        assert "secret" not in error.message and "owner@example.com" not in error.message
        assert error.details == []
    inside = scope_error(None, body=SQLAlchemyError("SELECT * FROM risk_flags"))
    assert inside.code is ErrorCode.DATABASE_UNAVAILABLE


def test_transaction_scope_lets_application_errors_through_and_unexpected_errors_bubble() -> None:
    domain = scope_error(None, body=AppException(ErrorCode.STALE_RESOURCE))
    assert domain.code is ErrorCode.STALE_RESOURCE

    async def scenario() -> None:
        async with SqlTransactionScope(FakeSession())():  # type: ignore[arg-type]
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        asyncio.run(scenario())
