import asyncio
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from types import TracebackType
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import (
    hash_case_token,
    is_well_formed_case_token,
    verify_case_token,
)
from app.features.casework.application.composition import build_sql_runtime
from app.features.casework.domain.action_plan import SourceRefValue
from app.features.casework.domain.reader_notes import CLAIMED_RECEIPT, ReaderNote
from app.features.casework.domain.records import (
    ActionItem,
    Case,
    CaseEntityLink,
    Entity,
    Evidence,
    ExtractedField,
)
from app.features.casework.domain.states import (
    ActionStatus,
    CaseStatus,
    EntityRole,
    EntityType,
    EvidenceType,
    FieldStatus,
    LinkSource,
    ProcessingStatus,
    ReporterRole,
)
from app.features.casework.infrastructure.agent_plan import LibraryActionPlanner
from app.features.casework.infrastructure.models.action_items import ActionItemModel
from app.features.casework.infrastructure.models.entities import EntityModel
from app.features.casework.infrastructure.models.evidence import EvidenceModel
from app.features.casework.infrastructure.repositories.action_items import (
    SqlActionItemRepository,
    source_payload,
    to_action_item,
)
from app.features.casework.infrastructure.repositories.cases import SqlCaseRepository
from app.features.casework.infrastructure.repositories.documents import (
    SqlDocumentRepository,
)
from app.features.casework.infrastructure.repositories.entities import (
    SqlEntityRepository,
)
from app.features.casework.infrastructure.repositories.evidence import (
    SqlEvidenceRepository,
    note_payload,
    to_evidence,
)
from app.features.casework.infrastructure.repositories.fields import SqlFieldRepository
from app.features.casework.infrastructure.repositories.follow_ups import (
    SqlQuestionRepository,
)
from app.features.casework.infrastructure.repositories.transactions import (
    SqlTransactionRepository,
)
from app.features.casework.infrastructure.tokens import HmacTokenIssuer
from app.features.casework.infrastructure.transaction_scope import SqlTransactionScope
from app.features.casework.tests.fakes import build_world
from app.features.casework.tests.support import (
    API_PREFIX,
    CONSENT,
    CaseClient,
    assert_envelope,
    build_app,
    create_case,
    error_code,
    png_bytes,
    vision_output,
)

NOW = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)
SIGNING_SECRET = "signing-test-secret-" + "g" * 32


class StubResult:
    def __init__(self, scalar: Any = None) -> None:
        self.scalar = scalar

    def scalar_one_or_none(self) -> Any:
        return self.scalar

    def scalar_one(self) -> Any:
        return self.scalar

    def scalars(self) -> Iterator[Any]:
        return iter(())

    def all(self) -> list[Any]:
        return []


class RecordingSession:
    def __init__(self, scalar: Any = None) -> None:
        self.statements: list[str] = []
        self.scalar = scalar

    async def execute(self, statement: Any, parameters: Any = None) -> StubResult:
        compiled = statement.compile(dialect=postgresql.dialect())
        self.statements.append(" ".join(str(compiled).split()))
        return StubResult(self.scalar)


def case_record() -> Case:
    return Case(
        id=uuid4(),
        status=CaseStatus.CREATED,
        reporter_role=ReporterRole.VICTIM,
        helper_info=None,
        incident_summary=None,
        incident_at=None,
        urgent_score=0,
        consent_version="v1",
        consented_at=NOW,
        created_at=NOW,
        updated_at=NOW,
        expires_at=NOW,
    )


def run_all(session: RecordingSession) -> list[str]:
    case = case_record()
    evidence = Evidence(
        uuid4(), case.id, EvidenceType.IMAGE, "a.png", "image/png", 3, b"x" * 32, "evidence/" + "a" * 32 + ".png",
        None, ProcessingStatus.PENDING, None, NOW,
    )
    field = ExtractedField(uuid4(), case.id, None, "victim.phone", "x", 0.5, FieldStatus.EXTRACTED, None, None, NOW, NOW, 1)

    async def scenario() -> None:
        cases = SqlCaseRepository(session)  # type: ignore[arg-type]
        await cases.add(case, b"h" * 32)
        await cases.load(case.id, lock=True)
        await cases.load(case.id, lock=False)
        await cases.save(case)
        await cases.expired_page(NOW, 10, (NOW, case.id))
        await cases.list_by_status([CaseStatus.READY], 5, (NOW, case.id))
        await cases.delete(case.id)
        evidence_repo = SqlEvidenceRepository(session)  # type: ignore[arg-type]
        await evidence_repo.add(evidence)
        await evidence_repo.list(case.id)
        await evidence_repo.get(case.id, evidence.id)
        await evidence_repo.set_processing(evidence.id, ProcessingStatus.FAILED, "X")
        await evidence_repo.storage_keys(case.id)
        await evidence_repo.delete(evidence.id)
        fields = SqlFieldRepository(session)  # type: ignore[arg-type]
        await fields.add_many([field])
        await fields.list(case.id)
        with pytest.raises(LookupError):
            await fields.save(field)
        transactions = SqlTransactionRepository(session)  # type: ignore[arg-type]
        await transactions.list(case.id)
        await transactions.delete_for_evidence(evidence.id)
        questions = SqlQuestionRepository(session)  # type: ignore[arg-type]
        await questions.list(case.id)
        items = SqlActionItemRepository(session)  # type: ignore[arg-type]
        await items.list(case.id)
        await items.delete_many([uuid4()])
        documents = SqlDocumentRepository(session)  # type: ignore[arg-type]
        await documents.list(case.id)
        await documents.find(case.id, "statement", None, b"s" * 32)
        await documents.storage_keys(case.id)
        entities = SqlEntityRepository(session)  # type: ignore[arg-type]
        await entities.by_ids([uuid4()])
        await entities.replace_links(
            case.id,
            [CaseEntityLink(case.id, uuid4(), EntityRole.RECIPIENT, LinkSource.TRANSACTION, None)],
        )
        await entities.linked(case.id)
        await entities.linked_entity_ids(case.id)

    asyncio.run(scenario())
    return session.statements


def test_every_repository_statement_compiles_for_postgresql() -> None:
    statements = run_all(RecordingSession())
    joined = "\n".join(statements)
    assert "FOR UPDATE" in joined
    assert sum("FOR UPDATE" in statement for statement in statements) == 1
    assert "IS NOT DISTINCT FROM" in joined
    assert "(cases.created_at, cases.id) >" in joined
    assert "DELETE FROM cases WHERE cases.id =" in joined
    assert "INSERT INTO case_entities" in joined
    assert not any("risk_flags" in statement or "appeals" in statement for statement in statements)
    assert not any(statement.startswith("DELETE FROM entities") for statement in statements)


def test_entity_upsert_never_overwrites_and_returns_the_stored_row() -> None:
    stored = EntityModel(
        id=uuid4(),
        entity_type="bank_account",
        fingerprint=b"f" * 32,
        masked_value="VCB •••• 5678",
    )
    session = RecordingSession(scalar=stored)
    entity = asyncio.run(
        SqlEntityRepository(session).upsert(EntityType.BANK_ACCOUNT, b"f" * 32, "VCB •••• 5678")  # type: ignore[arg-type]
    )
    assert isinstance(entity, Entity) and entity.id == stored.id
    assert "ON CONFLICT (entity_type, fingerprint) DO NOTHING" in session.statements[0]
    assert "DO UPDATE" not in session.statements[0]


class FakeBegin:
    def __init__(self, session: "FakeSession") -> None:
        self.session = session

    async def __aenter__(self) -> None:
        self.session.events.append("begin")

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.session.events.append("rollback" if exc_type else "commit")
        if self.session.fail_commit and exc_type is None:
            raise SQLAlchemyError("could not serialize access host=db.internal")


class FakeSession:
    def __init__(self, fail_commit: bool = False) -> None:
        self.events: list[str] = []
        self.fail_commit = fail_commit

    def begin(self) -> FakeBegin:
        return FakeBegin(self)


def test_transaction_scope_commits_rolls_back_and_translates_database_errors() -> None:
    async def scenario() -> list[str]:
        session = FakeSession()
        scope = SqlTransactionScope(session)  # type: ignore[arg-type]
        async with scope() as repos:
            assert repos.cases is not None
        with pytest.raises(AppException) as business:
            async with scope():
                raise AppException(ErrorCode.CASE_NOT_FOUND)
        assert business.value.code is ErrorCode.CASE_NOT_FOUND
        with pytest.raises(AppException) as database:
            async with scope():
                raise SQLAlchemyError("SELECT secret FROM somewhere")
        assert database.value.code is ErrorCode.DATABASE_UNAVAILABLE
        assert "secret" not in database.value.message
        with pytest.raises(RuntimeError):
            async with scope():
                raise RuntimeError("unexpected")
        failing = SqlTransactionScope(FakeSession(fail_commit=True))  # type: ignore[arg-type]
        with pytest.raises(AppException) as commit:
            async with failing():
                pass
        assert commit.value.code is ErrorCode.DATABASE_UNAVAILABLE
        return session.events

    assert asyncio.run(scenario()) == [
        "begin", "commit", "begin", "rollback", "begin", "rollback", "begin", "rollback",
    ]


def settings_with_secret() -> Settings:
    return Settings(_env_file=None, signing_secret=SIGNING_SECRET)


def test_token_issuer_is_deterministic_per_nonce_and_never_echoes_the_nonce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.features.casework.infrastructure.tokens.get_settings", settings_with_secret)
    issuer = HmacTokenIssuer()
    first = issuer.issue(b"a" * 32)
    assert issuer.issue(b"a" * 32) == first
    assert issuer.issue(b"b" * 32) != first
    assert is_well_formed_case_token(first) and len(first) >= 50
    assert (b"a" * 32).hex() not in first
    assert verify_case_token(first, hash_case_token(first))
    monkeypatch.setattr(
        "app.features.casework.infrastructure.tokens.get_settings",
        lambda: Settings(_env_file=None),
    )
    with pytest.raises(AppException) as raised:
        issuer.issue(b"a" * 32)
    assert raised.value.code is ErrorCode.SERVICE_UNAVAILABLE


def test_create_replay_with_production_token_issuer_never_stores_token_material(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.features.casework.infrastructure.tokens.get_settings", settings_with_secret)
    world = build_world()
    nonces: list[bytes] = []
    def recording_nonce() -> bytes:
        nonces.append(bytes([len(nonces) + 1]) * 32)
        return nonces[-1]
    runtime = replace(world.runtime, tokens=HmacTokenIssuer(), new_nonce=recording_nonce)
    client = TestClient(build_app(runtime), raise_server_exceptions=False)
    body = {"reporter_role": "victim", "helper_info": None, "consent": CONSENT}
    headers = {"Idempotency-Key": "create-key-0001"}
    created = client.post(f"{API_PREFIX}/cases", json=body, headers=headers)
    assert created.status_code == 201
    token = assert_envelope(created)["data"]["access_token"]
    replay = client.post(f"{API_PREFIX}/cases", json=body, headers=headers)
    assert replay.status_code == 409
    assert error_code(replay) == "IDEMPOTENCY_KEY_REUSED"
    assert token not in replay.text
    assert len(nonces) == 1
    stored = str(world.store.state.idempotency)
    assert token not in stored
    assert nonces[0].hex() not in stored and "nonce" not in stored


def test_idempotent_create_is_scoped_to_the_client_identity() -> None:
    world = build_world()
    client = TestClient(build_app(world.runtime), raise_server_exceptions=False)
    body = {"reporter_role": "victim", "helper_info": None, "consent": CONSENT}
    headers = {"Idempotency-Key": "shared-key-0001"}
    first = assert_envelope(client.post(f"{API_PREFIX}/cases", json=body, headers=headers))["data"]
    other_client = TestClient(build_app(world.runtime), client=("203.0.113.9", 5000), raise_server_exceptions=False)
    second = assert_envelope(other_client.post(f"{API_PREFIX}/cases", json=body, headers=headers))["data"]
    assert first["access_token"] != second["access_token"]
    assert len(world.store.state.cases) == 2


def test_processing_replay_is_scoped_to_the_case_token() -> None:
    world = build_world(vision_output())
    client = TestClient(build_app(world.runtime), raise_server_exceptions=False)
    first = create_case(client, world, "create-key-0001")
    second = create_case(client, world, "create-key-0002")
    for case in (first, second):
        case.upload(png_bytes(case.case_id.encode()))
    assert first.process("shared-process-key").status_code == 200
    assert second.process("shared-process-key").status_code == 200
    assert len(world.vision.calls) == 2


def test_upload_limits_are_enforced_before_the_files_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    world = build_world()
    client = TestClient(build_app(world.runtime), raise_server_exceptions=False)
    case: CaseClient = create_case(client, world)
    monkeypatch.setattr("app.features.casework.web.dependencies.MAX_UPLOAD_REQUEST_BYTES", 2_000)
    response = case.upload(png_bytes(b"x" * 3_000))
    assert response.status_code == 413
    assert error_code(response) == "REQUEST_TOO_LARGE"
    assert world.store.state.evidence == {} and world.storage.objects == {}


def test_upload_ownership_is_checked_before_the_body_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    world = build_world()
    client = TestClient(build_app(world.runtime), raise_server_exceptions=False)
    owner = create_case(client, world, "create-key-0001")
    intruder = create_case(client, world, "create-key-0002")
    monkeypatch.setattr("app.features.casework.web.dependencies.MAX_UPLOAD_REQUEST_BYTES", 2_000)
    files = [("files", ("a.png", png_bytes(b"x" * 3_000), "image/png"))]
    denied = client.post(owner.path("/evidence/images"), headers=intruder.headers, files=files)
    assert denied.status_code == 404
    assert error_code(denied) == "CASE_NOT_FOUND"
    assert world.store.state.evidence == {}


def test_sql_runtime_wires_the_library_planner() -> None:
    runtime = build_sql_runtime(object())  # type: ignore[arg-type]
    assert isinstance(runtime.planner, LibraryActionPlanner)


def test_action_item_sources_round_trip_through_the_json_column() -> None:
    reference = SourceRefValue("Công an TP Hà Nội (theo Báo Văn hóa)", "Công an TP Hà Nội", "Tiêu đề", "https://example.test/a", "30/11/2026")
    item = ActionItem(
        uuid4(), uuid4(), "call_bank_hotline:VCB", "Gọi tổng đài Vietcombank", "Gọi ngay", 89, NOW,
        ActionStatus.PENDING, None, NOW, NOW, 1, (reference,),
    )
    session = RecordingSession()
    asyncio.run(SqlActionItemRepository(session).add_many([item]))  # type: ignore[arg-type]
    assert "sources" in session.statements[0]
    model = ActionItemModel(
        id=item.id, case_id=item.case_id, rule_code=item.rule_code, title=item.title, instructions=item.instructions,
        priority=item.priority, due_at=item.due_at, status=item.status.value, completed_at=None,
        created_at=NOW, updated_at=NOW, version=1, sources=[source_payload(reference)],
    )
    assert to_action_item(model) == item
    model.sources = []
    assert to_action_item(model).sources == ()


def test_evidence_reader_notes_round_trip_through_the_json_column() -> None:
    notes = (ReaderNote(CLAIMED_RECEIPT, 12_000_000), ReaderNote(CLAIMED_RECEIPT, None))
    evidence = Evidence(
        uuid4(), uuid4(), EvidenceType.IMAGE, "a.png", "image/png", 3, b"x" * 32, "evidence/" + "b" * 32 + ".png",
        None, ProcessingStatus.PROCESSED, None, NOW, notes,
    )
    session = RecordingSession()
    asyncio.run(SqlEvidenceRepository(session).add(evidence))  # type: ignore[arg-type]
    assert "reader_notes" in session.statements[0]
    model = EvidenceModel(
        id=evidence.id, case_id=evidence.case_id, evidence_type="image", original_filename="a.png",
        mime_type="image/png", size_bytes=3, sha256=evidence.sha256, storage_key=evidence.storage_key,
        content_text=None, processing_status="processed", error_code=None, created_at=NOW,
        reader_notes=[note_payload(note) for note in notes],
    )
    assert to_evidence(model) == evidence
    assert [note_payload(note) for note in notes] == [
        {"kind": "claimed_receipt", "amount_vnd": 12_000_000},
        {"kind": "claimed_receipt", "amount_vnd": None},
    ]


def test_sql_runtime_wires_the_platform_adapters() -> None:
    runtime = build_sql_runtime(object())  # type: ignore[arg-type]
    assert isinstance(runtime.transaction, SqlTransactionScope)
    assert isinstance(runtime.tokens, HmacTokenIssuer)
    assert hasattr(runtime.storage, "signed_access") and hasattr(runtime.vision, "read_case") and hasattr(runtime.pdf, "render")
    assert runtime.now().tzinfo is not None

