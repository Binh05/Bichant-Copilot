import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import UUID

from app.features.casework.application import confirmed_reads, delete_case, facade
from app.features.casework.contracts import ConfirmedCaseCursor
from app.features.casework.tests.fakes import World
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    ready_case,
    request_documents,
)


def case_with_everything() -> CaseClient:
    case = ready_case()
    request_documents(case, ["statement", "evidence_index"])
    return case


def test_manual_delete_removes_database_rows_and_every_object() -> None:
    case = case_with_everything()
    world = case.world
    assert len(world.storage.objects) == 3
    response = case.call("DELETE")
    assert response.status_code == 200
    assert assert_envelope(response)["data"] == {"deleted": True}
    state = world.store.state
    assert state.cases == {} and state.evidence == {} and state.fields == {}
    assert state.transactions == {} and state.documents == {} and state.action_items == {}
    assert state.questions == {} and state.links == []
    assert world.storage.objects == {}
    again = case.call("DELETE")
    assert again.status_code == 404
    assert error_code(again) == "CASE_NOT_FOUND"


def test_storage_failure_keeps_database_and_allows_retry() -> None:
    case = case_with_everything()
    world = case.world
    world.storage.fail_delete = True
    response = case.call("DELETE")
    assert response.status_code == 503
    assert error_code(response) == "STORAGE_DELETE_FAILED"
    assert len(world.store.state.cases) == 1 and len(world.store.state.evidence) == 1
    assert len(world.store.state.documents) == 2
    world.storage.fail_delete = False
    assert case.call("DELETE").status_code == 200
    assert world.storage.objects == {} and world.store.state.cases == {}


def test_delete_requires_the_owning_token() -> None:
    client, world = build_client()
    owner = create_case(client, world, "create-key-0001")
    intruder = create_case(client, world, "create-key-0002")
    denied = client.delete(owner.path(), headers=intruder.headers)
    assert denied.status_code == 404
    assert error_code(denied) == "CASE_NOT_FOUND"
    assert len(world.store.state.cases) == 2


def test_expiry_uses_the_same_deletion_service_as_the_api() -> None:
    client, world = build_client()
    expiring = create_case(client, world, "create-key-0001")
    expiring.upload(png_bytes(b"expiring"))
    world.clock.advance(timedelta(hours=23))
    survivor = create_case(client, world, "create-key-0002")
    survivor.upload(png_bytes(b"survivor"))
    world.clock.advance(timedelta(hours=1, minutes=1))
    first_id = UUID(expiring.case_id)
    result = asyncio.run(delete_case.delete_expired_cases(world.runtime))
    assert (result.deleted_count, result.failed_count) == (1, 0)
    assert first_id not in world.store.state.cases and UUID(survivor.case_id) in world.store.state.cases
    assert len(world.storage.objects) == 1
    assert asyncio.run(delete_case.delete_expired_cases(world.runtime)).deleted_count == 0


def test_expiry_reports_affected_entities_and_isolates_failures() -> None:
    case = ready_case()
    world = case.world
    entity_ids = {entity_id for entity_id in (link.entity_id for link in world.store.state.links)}
    assert entity_ids
    world.clock.advance(timedelta(hours=25))
    world.storage.fail_delete = True
    failed = asyncio.run(delete_case.delete_expired_cases(world.runtime))
    assert (failed.deleted_count, failed.failed_count) == (0, 1)
    assert len(world.store.state.cases) == 1
    world.storage.fail_delete = False
    done = asyncio.run(delete_case.delete_expired_cases(world.runtime))
    assert (done.deleted_count, done.failed_count) == (1, 0)
    assert set(done.affected_entity_ids) == entity_ids
    assert world.store.state.cases == {} and world.storage.objects == {}
    assert set(world.store.state.entities) == entity_ids


def test_manual_delete_returns_the_same_deletion_contract() -> None:
    case = ready_case()
    world = case.world
    linked = {link.entity_id for link in world.store.state.links}
    result = asyncio.run(delete_case.delete_case(world.runtime, UUID(case.case_id), case.token))
    assert result.case_id == UUID(case.case_id)
    assert set(result.affected_entity_ids) == linked


def patch_standalone(monkeypatch, world: World) -> None:
    @asynccontextmanager
    async def standalone():
        yield world.runtime

    monkeypatch.setattr(facade, "standalone_runtime", standalone)


def test_public_facade_exposes_confirmed_cases_as_plain_dtos(monkeypatch) -> None:
    pending_client, world = build_client()
    pending = create_case(pending_client, world, "create-key-0001")
    pending.upload(png_bytes(b"pending"))
    pending.process()
    ready = ready_case()
    patch_standalone(monkeypatch, ready.world)
    page = asyncio.run(facade.list_confirmed_cases(limit=10))
    assert len(page.items) == 1 and page.next_cursor is None
    dto = page.items[0]
    assert str(dto.case_id) == ready.case_id and dto.status == "ready"
    assert dto.loss_vnd == 1_440_000 and dto.total_outgoing_vnd == 1_700_000
    assert len(dto.transactions) == 3
    assert {item.masked_value for item in dto.entities} == {"VCB •••• 5678"}
    assert dto.action_progress.total >= 4 and dto.action_progress.pending == dto.action_progress.total
    assert "victim" not in repr(dto).lower() and "Nguyen" not in repr(dto)
    single = asyncio.run(facade.get_confirmed_case(dto.case_id))
    assert single == dto
    assert asyncio.run(facade.get_confirmed_case(UUID(pending.case_id))) is None
    assert asyncio.run(facade.get_confirmed_case(UUID("00000000-0000-4000-8000-000000000000"))) is None


def test_facade_paginates_with_stable_cursor_and_hides_expired(monkeypatch) -> None:
    case = ready_case()
    world = case.world
    client, _ = build_client(world)
    for index in range(2):
        world.clock.advance(timedelta(minutes=1))
        extra = create_case(client, world, f"create-key-10{index}0")
        extra.reach_ready()
    patch_standalone(monkeypatch, world)
    first = asyncio.run(facade.list_confirmed_cases(limit=2))
    assert len(first.items) == 2 and isinstance(first.next_cursor, ConfirmedCaseCursor)
    second = asyncio.run(facade.list_confirmed_cases(limit=2, after=first.next_cursor))
    assert len(second.items) == 1 and second.next_cursor is None
    seen = {item.case_id for item in (*first.items, *second.items)}
    assert len(seen) == 3
    world.clock.advance(timedelta(hours=24))
    hidden = asyncio.run(confirmed_reads.list_confirmed_cases(world.runtime, 10, None))
    assert hidden.items == ()


def test_expiry_facade_deletes_through_the_standalone_runtime(monkeypatch) -> None:
    case = ready_case()
    world = case.world
    patch_standalone(monkeypatch, world)
    world.clock.advance(timedelta(hours=30))
    result = asyncio.run(facade.delete_expired_cases())
    assert result.deleted_count == 1 and world.store.state.cases == {}
