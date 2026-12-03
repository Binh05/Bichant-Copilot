import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.core.exceptions import AppException, ErrorCode
from app.core.security import hash_case_token
from app.features.casework.application import (
    delete_case,
    entity_cleanup,
    evidence_upload,
    facade,
    processing,
)
from app.features.casework.application.commands import IdempotencyContext, ImageUpload
from app.features.casework.application.staging import staged_objects
from app.features.casework.domain.normalization import bank_account_identity
from app.features.casework.domain.records import Case, Entity, Evidence
from app.features.casework.domain.states import (
    CaseStatus,
    EntityType,
    EvidenceType,
    ProcessingStatus,
    ReporterRole,
)
from app.features.casework.infrastructure.repositories.entities import (
    SqlEntityRepository,
)
from app.features.casework.tests.fakes import (
    START,
    MemoryCases,
    MemoryEntities,
    MemoryEvidence,
    MemoryStorage,
    World,
    build_world,
)
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    ready_case,
    vision_output,
)


def add_entity(world: World, index: int) -> UUID:
    entity = Entity(
        id=uuid4(),
        entity_type=EntityType.BANK_ACCOUNT,
        fingerprint=index.to_bytes(32, "big"),
        masked_value=f"VCB •••• {index:04d}",
    )
    world.store.state.entities[entity.id] = entity
    return entity.id


def linked_entities(world: World) -> set[UUID]:
    return {link.entity_id for link in world.store.state.links}


def patch_standalone(monkeypatch: pytest.MonkeyPatch, world: World) -> None:
    @asynccontextmanager
    async def standalone() -> Any:
        yield world.runtime

    monkeypatch.setattr(facade, "standalone_runtime", standalone)


def test_orphan_cleanup_deletes_only_unlinked_entities_and_reports_deterministically() -> None:
    case = ready_case()
    world = case.world
    linked = linked_entities(world)
    assert linked
    orphans = [add_entity(world, index) for index in range(3)]
    ghost = uuid4()
    request = [*linked, *reversed(orphans), orphans[0], ghost]
    result = asyncio.run(entity_cleanup.delete_orphan_entities(world.runtime, request))
    assert result.deleted_entity_ids == tuple(sorted(orphans))
    assert result.skipped_entity_ids == tuple(sorted({*linked, ghost}))
    assert result.deleted_count == 3
    assert linked <= set(world.store.state.entities)
    assert not set(orphans) & set(world.store.state.entities)
    again = asyncio.run(entity_cleanup.delete_orphan_entities(world.runtime, request))
    assert (again.deleted_entity_ids, again.deleted_count) == ((), 0)
    assert again.skipped_entity_ids == tuple(sorted({*linked, *orphans, ghost}))


def test_orphan_cleanup_result_carries_only_ids_and_counts() -> None:
    world = build_world()
    ids = [add_entity(world, index) for index in range(2)]
    result = asyncio.run(entity_cleanup.delete_orphan_entities(world.runtime, ids))
    text = repr(result)
    assert "VCB" not in text and "fingerprint" not in text
    assert set(vars(type(result))["__slots__"]) == {"deleted_entity_ids", "skipped_entity_ids", "deleted_count"}


def test_orphan_cleanup_handles_empty_input_without_opening_a_transaction() -> None:
    world = build_world()
    result = asyncio.run(entity_cleanup.delete_orphan_entities(world.runtime, []))
    assert (result.deleted_entity_ids, result.skipped_entity_ids, result.deleted_count) == ((), (), 0)
    assert world.store.commits == 0


def test_orphan_cleanup_is_one_transaction_across_chunks() -> None:
    world = build_world()
    ids = [add_entity(world, index) for index in range(1_100)]
    result = asyncio.run(entity_cleanup.delete_orphan_entities(world.runtime, ids))
    assert result.deleted_count == 1_100 and result.skipped_entity_ids == ()
    assert world.store.commits == 1 and world.store.state.entities == {}


def test_orphan_cleanup_rolls_back_every_chunk_when_one_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    world = build_world()
    ids = [add_entity(world, index) for index in range(1_100)]
    original = MemoryEntities.delete_orphans
    calls: list[int] = []

    async def failing(self: MemoryEntities, entity_ids: Any) -> list[UUID]:
        calls.append(len(entity_ids))
        if len(calls) == 2:
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE)
        return await original(self, entity_ids)

    monkeypatch.setattr(MemoryEntities, "delete_orphans", failing)
    with pytest.raises(AppException) as raised:
        asyncio.run(entity_cleanup.delete_orphan_entities(world.runtime, ids))
    assert raised.value.code is ErrorCode.DATABASE_UNAVAILABLE
    assert len(world.store.state.entities) == 1_100


def test_orphan_cleanup_is_exposed_through_the_public_facade(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.features.casework import api

    case = ready_case()
    world = case.world
    patch_standalone(monkeypatch, world)
    orphan = add_entity(world, 7)
    result = asyncio.run(api.delete_orphan_entities([orphan, *linked_entities(world)]))
    assert isinstance(result, api.OrphanEntityDeletion)
    assert result.deleted_entity_ids == (orphan,)


class ExecuteResult:
    def __init__(self, values: list[UUID]) -> None:
        self.values = values

    def scalars(self) -> Any:
        return iter(self.values)


class StatementSession:
    def __init__(self, candidates: list[UUID]) -> None:
        self.candidates = candidates
        self.statements: list[str] = []

    async def execute(self, statement: Any, parameters: Any = None) -> ExecuteResult:
        self.statements.append(" ".join(str(statement.compile(dialect=postgresql.dialect())).split()))
        return ExecuteResult(self.candidates)


def test_sql_orphan_delete_locks_candidates_then_deletes_only_rows_without_links() -> None:
    first, second = sorted([uuid4(), uuid4()])
    session = StatementSession([second, first])
    deleted = asyncio.run(SqlEntityRepository(session).delete_orphans([second, first]))  # type: ignore[arg-type]
    assert deleted == [first, second]
    lock, delete = session.statements
    assert "FOR UPDATE" in lock and "ORDER BY entities.id" in lock
    assert delete.startswith("DELETE FROM entities")
    assert "NOT (EXISTS (SELECT * FROM case_entities WHERE case_entities.entity_id = entities.id))" in delete
    assert "RETURNING entities.id" in delete
    assert not any("risk_flags" in statement for statement in session.statements)


def test_sql_orphan_delete_skips_the_delete_when_nothing_is_locked() -> None:
    session = StatementSession([])
    assert asyncio.run(SqlEntityRepository(session).delete_orphans([uuid4()])) == []  # type: ignore[arg-type]
    assert len(session.statements) == 1
    empty = StatementSession([])
    assert asyncio.run(SqlEntityRepository(empty).delete_orphans([])) == []  # type: ignore[arg-type]
    assert empty.statements == []


def make_expired_cases(world: World, count: int, *, earliest_first: bool = True) -> list[UUID]:
    ids: list[UUID] = []
    for index in range(count):
        offset = timedelta(minutes=(count - index) if earliest_first else (index + 1))
        case = Case(
            id=uuid4(),
            status=CaseStatus.CREATED,
            reporter_role=ReporterRole.VICTIM,
            helper_info=None,
            incident_summary=None,
            incident_at=None,
            urgent_score=0,
            consent_version="v1",
            consented_at=START,
            created_at=START - timedelta(days=2),
            updated_at=START - timedelta(days=2),
            expires_at=START - offset,
        )
        world.store.state.cases[case.id] = (case, bytes(32))
        ids.append(case.id)
    return ids


def attach_stored_image(world: World, case_id: UUID, name: str, *, failing: bool) -> str:
    key = f"evidence/{name}.png"
    world.storage.objects[key] = b"img"
    evidence = Evidence(
        uuid4(), case_id, EvidenceType.IMAGE, "a.png", "image/png", 3, name.encode().ljust(32, b"0"), key,
        None, ProcessingStatus.PENDING, None, START,
    )
    world.store.state.evidence[evidence.id] = evidence
    if failing:
        world.storage.fail_keys.add(key)
    return key


def run_expiry(world: World, **options: int) -> Any:
    return asyncio.run(asyncio.wait_for(delete_case.delete_expired_cases(world.runtime, **options), timeout=60))


@pytest.mark.parametrize("count", [99, 100, 101, 250])
def test_expiry_drains_every_expired_case_beyond_one_batch(count: int) -> None:
    world = build_world()
    make_expired_cases(world, count)
    survivor = create_case(build_client(world)[0], world).case_id
    result = run_expiry(world)
    assert (result.deleted_count, result.failed_count) == (count, 0)
    assert set(world.store.state.cases) == {UUID(survivor)}


def test_expiry_attempts_each_failing_case_once_per_run_and_still_drains_the_rest() -> None:
    world = build_world()
    ids = make_expired_cases(world, 260)
    failing_keys = [attach_stored_image(world, ids[index], f"bad{index}", failing=True) for index in range(3)]
    healthy_key = attach_stored_image(world, ids[200], "good", failing=False)
    result = run_expiry(world)
    assert (result.deleted_count, result.failed_count) == (257, 3)
    assert set(world.store.state.cases) == set(ids[:3])
    assert [world.storage.delete_calls.count(key) for key in failing_keys] == [1, 1, 1]
    assert world.storage.delete_calls.count(healthy_key) == 1 and healthy_key not in world.storage.objects
    again = run_expiry(world)
    assert (again.deleted_count, again.failed_count) == (0, 3)
    assert [world.storage.delete_calls.count(key) for key in failing_keys] == [2, 2, 2]
    world.storage.fail_keys.clear()
    done = run_expiry(world)
    assert (done.deleted_count, done.failed_count) == (3, 0) and world.store.state.cases == {}


def test_expiry_with_small_batches_visits_every_case_exactly_once() -> None:
    world = build_world()
    ids = make_expired_cases(world, 7)
    keys = [attach_stored_image(world, case_id, f"k{index}", failing=index == 3) for index, case_id in enumerate(ids)]
    result = run_expiry(world, limit=2)
    assert (result.deleted_count, result.failed_count) == (6, 1)
    assert [world.storage.delete_calls.count(key) for key in keys] == [1] * 7


class SlowStorage(MemoryStorage):
    async def delete(self, key: str) -> None:
        await asyncio.sleep(0.05)
        await super().delete(key)


def test_staged_objects_are_removed_when_the_request_is_cancelled() -> None:
    storage = MemoryStorage()

    async def scenario() -> None:
        started = asyncio.Event()

        async def work() -> None:
            async with staged_objects(storage) as staged:
                await staged.put("evidence", b"first", "png")
                await staged.put("evidence", b"second", "png")
                started.set()
                await asyncio.sleep(60)

        task = asyncio.create_task(work())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()

    asyncio.run(scenario())
    assert storage.objects == {} and len(storage.delete_calls) == 2


def test_staged_cleanup_finishes_even_if_cancelled_again_during_cleanup() -> None:
    storage = SlowStorage()

    async def scenario() -> None:
        started = asyncio.Event()

        async def work() -> None:
            async with staged_objects(storage) as staged:
                await staged.put("evidence", b"first", "png")
                await staged.put("evidence", b"second", "png")
                started.set()
                await asyncio.sleep(60)

        task = asyncio.create_task(work())
        await started.wait()
        task.cancel()
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.3)

    asyncio.run(scenario())
    assert storage.objects == {}


def test_staged_objects_still_clean_up_and_reraise_on_ordinary_errors() -> None:
    storage = MemoryStorage()

    async def scenario() -> None:
        async with staged_objects(storage) as staged:
            await staged.put("evidence", b"x", "png")
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE)

    with pytest.raises(AppException):
        asyncio.run(scenario())
    assert storage.objects == {}


def test_cancelled_upload_leaves_no_object_and_no_row(monkeypatch: pytest.MonkeyPatch) -> None:
    client, world = build_client()
    case = create_case(client, world)

    async def cancelled(self: Any, evidence: Any) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr("app.features.casework.tests.fakes.MemoryEvidence.add", cancelled)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            evidence_upload.upload_images(
                world.runtime, UUID(case.case_id), case.token, [ImageUpload("a.png", png_bytes(b"cancel"))]
            )
        )
    assert world.storage.objects == {} and world.store.state.evidence == {}


def wrong_token_headers(world: World, client: Any) -> dict[str, str]:
    other = create_case(client, world, "create-key-9999")
    return other.headers


def test_wrong_token_never_reaches_the_row_lock() -> None:
    client, world = build_client()
    case = create_case(client, world)
    intruder = wrong_token_headers(world, client)
    item = "00000000-0000-4000-8000-000000000000"
    attempts = [
        ("DELETE", "", {}),
        ("POST", "/evidence/text", {"json": {"content": "x"}}),
        ("POST", "/processing", {"headers": {"Idempotency-Key": "process-key-0001"}}),
        ("PATCH", f"/action-items/{item}", {"json": {"status": "done"}, "headers": {"If-Match": '"1"'}}),
        ("PATCH", f"/fields/{item}", {"json": {"action": "reject"}, "headers": {"If-Match": '"1"'}}),
        ("POST", "/confirm", {}),
    ]
    for method, suffix, extra in attempts:
        world.store.case_loads.clear()
        headers = {**intruder, **extra.pop("headers", {})}
        response = client.request(method, case.path(suffix), headers=headers, **extra)
        assert response.status_code == 404 and error_code(response) == "CASE_NOT_FOUND", (method, suffix)
        assert world.store.case_loads, (method, suffix)
        assert not any(world.store.case_loads), (method, suffix, world.store.case_loads)


def test_unknown_and_expired_cases_never_reach_the_row_lock() -> None:
    client, world = build_client()
    case = create_case(client, world)
    world.store.case_loads.clear()
    missing = client.delete(f"/api/v1/cases/{uuid4()}", headers=case.headers)
    assert missing.status_code == 404 and world.store.case_loads and not any(world.store.case_loads)
    world.clock.advance(timedelta(hours=25))
    world.store.case_loads.clear()
    expired = case.call("DELETE")
    assert expired.status_code == 404 and not any(world.store.case_loads)


def test_valid_token_reads_without_lock_then_locks_and_revalidates() -> None:
    client, world = build_client()
    case = create_case(client, world)
    world.store.case_loads.clear()
    assert case.call("POST", "/evidence/text", json={"content": "hello"}).status_code == 201
    assert world.store.case_loads == [False, True]
    world.store.case_loads.clear()
    assert case.call("GET", "").status_code == 200
    assert world.store.case_loads and not any(world.store.case_loads)


def test_case_removed_between_the_unlocked_read_and_the_lock_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    client, world = build_client()
    case = create_case(client, world)
    original = MemoryCases.load

    async def racing(self: MemoryCases, case_id: UUID, *, lock: bool) -> Any:
        result = await original(self, case_id, lock=lock)
        if not lock:
            self.store.state.cases.pop(case_id, None)
        return result

    monkeypatch.setattr(MemoryCases, "load", racing)
    with pytest.raises(AppException) as raised:
        asyncio.run(delete_case.delete_case(world.runtime, UUID(case.case_id), case.token))
    assert raised.value.code is ErrorCode.CASE_NOT_FOUND


def first_action(case: CaseClient) -> dict[str, Any]:
    items = assert_envelope(case.call("GET", "/action-items"))["data"]["items"]
    return dict(items[0])


def test_action_item_patch_requires_a_matching_if_match_header() -> None:
    case = ready_case()
    item = first_action(case)
    path = f"/action-items/{item['id']}"
    missing = case.call("PATCH", path, json={"status": "done"})
    assert missing.status_code == 400 and error_code(missing) == "INVALID_REQUEST"
    assert missing.json()["error"]["details"][0]["field"] == "If-Match"
    stale = case.call("PATCH", path, json={"status": "done"}, headers={"If-Match": '"99"'})
    assert stale.status_code == 409 and error_code(stale) == "STALE_RESOURCE"
    assert first_action(case)["status"] == "pending"
    fresh = case.call("PATCH", path, json={"status": "done"}, headers={"If-Match": f'"{item["version"]}"'})
    assert fresh.status_code == 200 and fresh.headers["ETag"] == f'"{item["version"] + 1}"'
    replay = case.call("PATCH", path, json={"status": "skipped"}, headers={"If-Match": f'"{item["version"]}"'})
    assert replay.status_code == 409 and error_code(replay) == "STALE_RESOURCE"
    assert first_action(case)["status"] == "done"


def test_action_item_missing_if_match_does_not_hide_unknown_item() -> None:
    case = ready_case()
    unknown = case.call("PATCH", f"/action-items/{uuid4()}", json={"status": "done"})
    assert unknown.status_code == 404 and error_code(unknown) == "RESOURCE_NOT_FOUND"


@pytest.mark.parametrize(
    ("account", "masked"),
    [
        ("1234", "VCB •••• 34"),
        ("12345", "VCB •••• 45"),
        ("123456", "VCB •••• 456"),
        ("1234567", "VCB •••• 567"),
        ("12345678", "VCB •••• 5678"),
        ("970412345678", "VCB •••• 5678"),
    ],
)
def test_account_mask_never_reveals_more_than_half_of_a_short_account(account: str, masked: str) -> None:
    assert bank_account_identity(account, "vcb").masked == masked


def test_four_character_account_is_not_fully_visible_in_stored_entities() -> None:
    client, world = build_client(account={"account_number": "1234", "bank_code": "VCB"})
    case = create_case(client, world)
    case.reach_ready()
    masked = {entity.masked_value for entity in world.store.state.entities.values()}
    assert masked == {"VCB •••• 34"}
    assert "1234" not in str(masked)


def pending_case() -> tuple[CaseClient, World]:
    client, world = build_client()
    case = create_case(client, world)
    assert case.upload(png_bytes(b"race")).status_code == 201
    return case, world


def process_context(case: CaseClient, key: str = "process-key-0001") -> IdempotencyContext:
    return IdempotencyContext(
        key=key,
        principal=hash_case_token(case.token).hex(),
        method="POST",
        path=case.path("/processing"),
    )


def test_vision_runs_outside_every_database_transaction() -> None:
    case, world = pending_case()
    assert case.process().status_code == 200
    assert world.vision.open_transactions_during_read == [0]
    assert world.store.open_transactions == 0


def test_retry_also_reads_outside_a_transaction() -> None:
    case, world = pending_case()
    world.vision.output = AppException(ErrorCode.FIELD_VALUE_INVALID)
    assert case.process().status_code == 422
    evidence_id = next(iter(world.store.state.evidence))
    assert world.store.state.evidence[evidence_id].processing_status is ProcessingStatus.FAILED
    world.vision.output = vision_output()
    retried = case.call("POST", f"/evidence/{evidence_id}/retry")
    assert retried.status_code == 200
    assert world.vision.open_transactions_during_read == [0, 0]


def test_retry_aborts_when_the_failed_evidence_changed_during_the_provider_call() -> None:
    case, world = pending_case()
    evidence_id = next(iter(world.store.state.evidence))
    world.vision.output = AppException(ErrorCode.FIELD_VALUE_INVALID)
    assert case.process().status_code == 422
    world.vision.output = vision_output()

    async def processed_elsewhere() -> None:
        stored = world.store.state.evidence[evidence_id]
        world.store.state.evidence[evidence_id] = replace(stored, processing_status=ProcessingStatus.PROCESSED)

    world.vision.during_read = processed_elsewhere
    response = case.call("POST", f"/evidence/{evidence_id}/retry")
    assert response.status_code == 409 and error_code(response) == "INVALID_EVIDENCE_STATE"
    assert world.store.state.fields == {} and world.store.state.transactions == {}


def test_retry_aborts_when_the_evidence_is_deleted_during_the_provider_call() -> None:
    case, world = pending_case()
    evidence_id = next(iter(world.store.state.evidence))
    world.vision.output = AppException(ErrorCode.FIELD_VALUE_INVALID)
    assert case.process().status_code == 422
    world.vision.output = vision_output()

    async def delete_evidence() -> None:
        await MemoryEvidence(world.store).delete(evidence_id)

    world.vision.during_read = delete_evidence
    response = case.call("POST", f"/evidence/{evidence_id}/retry")
    assert response.status_code == 404 and error_code(response) == "RESOURCE_NOT_FOUND"
    assert world.store.state.fields == {}


def test_processing_aborts_when_evidence_is_deleted_during_the_provider_call() -> None:
    case, world = pending_case()
    before = len(world.store.state.idempotency)

    async def delete_evidence() -> None:
        for key in list(world.store.state.evidence):
            await MemoryEvidence(world.store).delete(key)

    world.vision.during_read = delete_evidence
    response = case.process()
    assert response.status_code == 409 and error_code(response) == "INVALID_CASE_STATE"
    assert world.store.state.fields == {} and world.store.state.transactions == {}
    assert len(world.store.state.idempotency) == before


def test_processing_aborts_when_new_evidence_arrives_during_the_provider_call() -> None:
    case, world = pending_case()
    before = len(world.store.state.idempotency)
    original = next(iter(world.store.state.evidence.values()))

    async def add_evidence() -> None:
        late = Evidence(
            uuid4(), original.case_id, EvidenceType.TEXT, None, "text/plain; charset=utf-8", 3, b"l" * 32, None,
            "late", ProcessingStatus.PENDING, None, START,
        )
        world.store.state.evidence[late.id] = late

    world.vision.during_read = add_evidence
    response = case.process()
    assert response.status_code == 409 and error_code(response) == "INVALID_CASE_STATE"
    assert world.store.state.fields == {} and world.store.state.transactions == {}
    assert world.store.state.evidence[original.id].processing_status is ProcessingStatus.PENDING
    assert len(world.store.state.idempotency) == before
    again = case.process(key="process-key-0002")
    assert again.status_code == 200
    assert {item.processing_status for item in world.store.state.evidence.values()} == {ProcessingStatus.PROCESSED}


def test_processing_aborts_when_the_same_evidence_was_processed_by_another_request() -> None:
    case, world = pending_case()
    before = len(world.store.state.idempotency)
    evidence_id = next(iter(world.store.state.evidence))

    async def finish_elsewhere() -> None:
        stored = world.store.state.evidence[evidence_id]
        world.store.state.evidence[evidence_id] = replace(stored, processing_status=ProcessingStatus.PROCESSED)

    world.vision.during_read = finish_elsewhere
    response = case.process()
    assert response.status_code == 409 and error_code(response) == "INVALID_CASE_STATE"
    assert world.store.state.fields == {} and world.store.state.transactions == {}
    assert len(world.store.state.idempotency) == before


def test_processing_returns_not_found_when_the_case_is_deleted_during_the_provider_call() -> None:
    case, world = pending_case()
    before = len(world.store.state.idempotency)

    async def delete_case_now() -> None:
        await MemoryCases(world.store).delete(UUID(case.case_id))

    world.vision.during_read = delete_case_now
    response = case.process()
    assert response.status_code == 404 and error_code(response) == "CASE_NOT_FOUND"
    assert world.store.state.fields == {} and len(world.store.state.idempotency) == before


def test_processing_revalidates_the_token_after_the_provider_call() -> None:
    case, world = pending_case()

    async def rotate_token() -> None:
        stored, _ = world.store.state.cases[UUID(case.case_id)]
        world.store.state.cases[UUID(case.case_id)] = (stored, hash_case_token("gv_case_" + "z" * 43))

    world.vision.during_read = rotate_token
    response = case.process()
    assert response.status_code == 404 and error_code(response) == "CASE_NOT_FOUND"
    assert world.store.state.fields == {}


def test_processing_revalidates_expiry_after_the_provider_call() -> None:
    case, world = pending_case()

    async def expire() -> None:
        world.clock.advance(timedelta(hours=25))

    world.vision.during_read = expire
    response = case.process()
    assert response.status_code == 404 and error_code(response) == "CASE_NOT_FOUND"
    assert world.store.state.fields == {}


def test_concurrent_request_with_the_same_key_replays_instead_of_double_writing() -> None:
    case, world = pending_case()
    before = len(world.store.state.idempotency)
    context = process_context(case)

    async def competing_request() -> None:
        await processing.process_case(world.runtime, UUID(case.case_id), case.token, context)

    world.vision.during_read = competing_request
    response = case.process()
    assert response.status_code == 200
    assert len(world.vision.calls) == 2
    fields = [item.field_key for item in world.store.state.fields.values()]
    assert len(fields) == len(set(fields))
    assert len(world.store.state.transactions) == 4
    assert len(world.store.state.idempotency) == before + 1
    replay = case.process()
    assert replay.status_code == 200 and len(world.vision.calls) == 2


def test_sequential_replay_with_the_same_key_never_calls_the_provider_again() -> None:
    case, world = pending_case()
    first = case.process()
    second = case.process()
    assert first.json()["data"] == second.json()["data"]
    assert len(world.vision.calls) == 1


def test_permanent_failure_is_not_recorded_over_evidence_that_changed_meanwhile() -> None:
    case, world = pending_case()
    evidence_id = next(iter(world.store.state.evidence))
    world.vision.output = AppException(ErrorCode.FIELD_VALUE_INVALID)

    async def process_elsewhere() -> None:
        stored = world.store.state.evidence[evidence_id]
        world.store.state.evidence[evidence_id] = replace(stored, processing_status=ProcessingStatus.PROCESSED)

    world.vision.during_read = process_elsewhere
    response = case.process()
    assert response.status_code == 422 and error_code(response) == "FIELD_VALUE_INVALID"
    assert world.store.state.evidence[evidence_id].processing_status is ProcessingStatus.PROCESSED


def test_permanent_failure_is_recorded_when_nothing_changed() -> None:
    case, world = pending_case()
    evidence_id = next(iter(world.store.state.evidence))
    world.vision.output = AppException(ErrorCode.FIELD_VALUE_INVALID)
    response = case.process()
    assert response.status_code == 422
    stored = world.store.state.evidence[evidence_id]
    assert stored.processing_status is ProcessingStatus.FAILED and stored.error_code == "FIELD_VALUE_INVALID"
    assert world.store.state.fields == {}


def test_transient_provider_failure_leaves_evidence_pending_and_writes_nothing() -> None:
    case, world = pending_case()
    before = len(world.store.state.idempotency)
    world.vision.output = None
    response = case.process()
    assert response.status_code == 503 and error_code(response) == "MODEL_UNAVAILABLE"
    assert {item.processing_status for item in world.store.state.evidence.values()} == {ProcessingStatus.PENDING}
    assert world.store.state.fields == {} and len(world.store.state.idempotency) == before


def test_ready_case_replay_without_pending_evidence_does_not_call_the_provider() -> None:
    case = ready_case()
    calls = len(case.world.vision.calls)
    response = case.process(key="process-key-0777")
    assert response.status_code == 200 and len(case.world.vision.calls) == calls
    assert response.json()["data"]["status"] == "ready"
