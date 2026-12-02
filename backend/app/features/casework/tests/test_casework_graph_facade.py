import ast
import asyncio
import dataclasses
import typing
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import AppException, ErrorCode
from app.features.casework import api as casework_api
from app.features.casework import contracts
from app.features.casework.application import facade, graph_reads
from app.features.casework.domain.records import (
    Case,
    CaseEntityLink,
    Entity,
    Transaction,
)
from app.features.casework.domain.states import (
    CaseStatus,
    Direction,
    EntityRole,
    EntityType,
    LinkSource,
    ReporterRole,
)
from app.features.casework.infrastructure.repositories.graph import SqlGraphRepository
from app.features.casework.tests.fakes import (
    MemoryGraph,
    World,
    build_world,
    fake_fingerprint,
)
from app.features.casework.tests.support import build_client, create_case, vision_output
from app.features.casework.tests.test_casework_infrastructure import RecordingSession

ACCOUNT_KEY = "VCB:970412345678"
OTHER_ACCOUNT = {"account_number": "111122223333", "bank_code": "ACB"}
FEATURE_ROOT = Path(__file__).parents[1]
FORBIDDEN_FIELD_NAMES = {
    "fingerprint",
    "access_token",
    "access_token_hash",
    "token_hash",
    "storage_key",
    "account_number",
    "victim_profile",
    "raw_value",
    "confirmed_value",
    "content_text",
    "session",
}


def run(awaitable):
    return asyncio.run(awaitable)


def patch_standalone(monkeypatch: pytest.MonkeyPatch, world: World) -> None:
    @asynccontextmanager
    async def standalone():
        yield world.runtime

    monkeypatch.setattr(facade, "standalone_runtime", standalone)


def seed_case(
    world: World,
    *,
    status: CaseStatus = CaseStatus.READY,
    lifetime: timedelta = timedelta(hours=24),
    offset_seconds: int = 0,
) -> Case:
    now = world.clock()
    case = Case(
        id=uuid4(),
        status=status,
        reporter_role=ReporterRole.VICTIM,
        helper_info=None,
        incident_summary=None,
        incident_at=now,
        urgent_score=10,
        consent_version="v1",
        consented_at=now,
        created_at=now + timedelta(seconds=offset_seconds),
        updated_at=now,
        expires_at=now + lifetime,
    )
    world.store.state.cases[case.id] = (case, b"h" * 32)
    return case


def seed_entity(
    world: World,
    value: str = ACCOUNT_KEY,
    entity_type: EntityType = EntityType.BANK_ACCOUNT,
) -> Entity:
    entity = Entity(
        id=uuid4(),
        entity_type=entity_type,
        fingerprint=fake_fingerprint(value),
        masked_value=f"masked {value[-4:]}",
    )
    world.store.state.entities[entity.id] = entity
    return entity


def seed_link(
    world: World,
    case: Case,
    entity: Entity,
    role: EntityRole = EntityRole.RECIPIENT,
    source: LinkSource = LinkSource.CONFIRMED_FIELD,
) -> None:
    world.store.state.links.append(CaseEntityLink(case.id, entity.id, role, source, None))


def seed_transaction(world: World, case: Case, direction: Direction, amount: int, confirmed: bool) -> None:
    now = world.clock()
    transaction = Transaction(
        id=uuid4(),
        case_id=case.id,
        evidence_id=None,
        counterparty_entity_id=None,
        direction=direction,
        amount_vnd=amount,
        occurred_at=now,
        transaction_code=None,
        bank_name=None,
        counterparty_name=None,
        is_confirmed=confirmed,
        created_at=now,
        updated_at=now,
        version=1,
    )
    world.store.state.transactions[transaction.id] = transaction


def find(world: World, value: str = ACCOUNT_KEY):
    return run(graph_reads.find_confirmed_bank_account(world.runtime, fake_fingerprint(value)))


def graph_of(world: World, case: Case):
    return run(graph_reads.read_confirmed_graph(world.runtime, case.id))


def ready_cases(second_account: dict[str, str] | None = None) -> tuple[World, list[UUID], object]:
    client, world = build_client()
    first = create_case(client, world, "create-key-0001")
    first.reach_ready()
    world.clock.advance(timedelta(minutes=1))
    if second_account is not None:
        world.vision.output = vision_output(account=second_account)
    second = create_case(client, world, "create-key-0002")
    second.reach_ready()
    return world, [UUID(first.case_id), UUID(second.case_id)], (first, second)


def test_matching_fingerprint_returns_distinct_case_support_without_identifiers() -> None:
    world, (_, _), _ = ready_cases()
    support = find(world)
    assert support is not None
    assert support.entity_type == "bank_account"
    assert support.masked_value.endswith("5678") and "970412345678" not in support.masked_value
    assert support.supporting_case_count == 2
    assert support.recipient_case_count == 2
    assert {field.name for field in dataclasses.fields(support)} == {
        "entity_id",
        "entity_type",
        "masked_value",
        "supporting_case_count",
        "recipient_case_count",
    }
    entity_ids = {link.entity_id for link in world.store.state.links}
    assert support.entity_id in entity_ids
    assert str(fake_fingerprint(ACCOUNT_KEY)) not in repr(support)


def test_nonmatching_fingerprint_and_invalid_input() -> None:
    world, _, _ = ready_cases()
    assert find(world, "VCB:000000000000") is None
    assert find(build_world(), ACCOUNT_KEY) is None
    for invalid in (b"", b"short", b"x" * 33, "text"):
        with pytest.raises(AppException) as raised:
            run(graph_reads.find_confirmed_bank_account(world.runtime, invalid))
        assert raised.value.code is ErrorCode.VALIDATION_ERROR


def test_phone_entities_are_not_returned_as_bank_accounts() -> None:
    world = build_world()
    case = seed_case(world)
    phone = seed_entity(world, "0912345678", EntityType.PHONE)
    seed_link(world, case, phone, EntityRole.CONTACT)
    assert find(world, "0912345678") is None
    assert run(graph_reads.read_entity_support(world.runtime, phone.id)).entity_type == "phone"


@pytest.mark.parametrize(
    ("status", "role", "source", "lifetime"),
    [
        (CaseStatus.NEEDS_REVIEW, EntityRole.RECIPIENT, LinkSource.CONFIRMED_FIELD, timedelta(hours=1)),
        (CaseStatus.PROCESSING, EntityRole.RECIPIENT, LinkSource.TRANSACTION, timedelta(hours=1)),
        (CaseStatus.READY, EntityRole.MENTIONED, LinkSource.CONFIRMED_FIELD, timedelta(hours=1)),
        (CaseStatus.READY, EntityRole.RECIPIENT, LinkSource.EVIDENCE, timedelta(hours=1)),
        (CaseStatus.READY, EntityRole.RECIPIENT, LinkSource.CONFIRMED_FIELD, timedelta(0)),
    ],
)
def test_unconfirmed_mentioned_evidence_and_expired_links_are_excluded(
    status: CaseStatus,
    role: EntityRole,
    source: LinkSource,
    lifetime: timedelta,
) -> None:
    world = build_world()
    case = seed_case(world, status=status, lifetime=lifetime)
    entity = seed_entity(world)
    seed_link(world, case, entity, role, source)
    assert find(world) is None
    assert run(graph_reads.read_entity_support(world.runtime, entity.id)) is None
    reconciliation = run(graph_reads.reconcile_entity_support(world.runtime, [entity.id]))
    assert reconciliation.supported == () and reconciliation.unsupported_entity_ids == (entity.id,)


def test_unconfirmed_links_do_not_inflate_the_count_of_a_confirmed_entity() -> None:
    world = build_world()
    entity = seed_entity(world)
    seed_link(world, seed_case(world), entity)
    seed_link(world, seed_case(world, status=CaseStatus.NEEDS_REVIEW), entity)
    seed_link(world, seed_case(world), entity, EntityRole.MENTIONED)
    seed_link(world, seed_case(world), entity, source=LinkSource.EVIDENCE)
    assert find(world).supporting_case_count == 1


def test_supporting_count_is_distinct_cases_and_recipient_count_is_separate() -> None:
    world = build_world()
    entity = seed_entity(world)
    both = seed_case(world)
    seed_link(world, both, entity, EntityRole.RECIPIENT, LinkSource.TRANSACTION)
    seed_link(world, both, entity, EntityRole.CONTACT)
    seed_link(world, seed_case(world, status=CaseStatus.CONFIRMED), entity, EntityRole.SENDER, LinkSource.TRANSACTION)
    seed_link(world, seed_case(world, status=CaseStatus.CLOSED), entity, EntityRole.CONTACT)
    support = find(world)
    assert support.supporting_case_count == 3
    assert support.recipient_case_count == 1


def test_two_cases_sharing_an_account_are_connected_and_different_accounts_are_not() -> None:
    world, (first_id, second_id), _ = ready_cases()
    other_world, (lone_id, other_id), _ = ready_cases(OTHER_ACCOUNT)
    joined = run(graph_reads.read_confirmed_graph(world.runtime, first_id))
    assert joined is not None and joined.anchor_case_id == first_id
    assert {item.case_id for item in joined.cases} == {first_id, second_id}
    assert all(item.loss_vnd == 6_440_000 for item in joined.cases)
    assert len(joined.entities) == 1
    node = joined.entities[0]
    assert node.supporting_case_count == 2 and node.recipient_case_count == 2
    assert node.roles == ("recipient",)
    assert {(edge.case_id, edge.entity_id) for edge in joined.edges} == {
        (first_id, node.entity_id),
        (second_id, node.entity_id),
    }
    apart = run(graph_reads.read_confirmed_graph(other_world.runtime, lone_id))
    assert [item.case_id for item in apart.cases] == [lone_id]
    assert {item.entity_id for item in apart.entities} == {edge.entity_id for edge in apart.edges}
    other = run(graph_reads.read_confirmed_graph(other_world.runtime, other_id))
    assert [item.case_id for item in other.cases] == [other_id]
    assert apart.entities[0].entity_id != other.entities[0].entity_id
    assert apart.entities[0].supporting_case_count == other.entities[0].supporting_case_count == 1


def entity_graph(world: World, entity: Entity):
    return run(graph_reads.read_confirmed_graph_for_entity(world.runtime, entity.id))


def test_entity_graph_matches_the_case_graph_of_the_earliest_supporting_case() -> None:
    world, (first_id, second_id), _ = ready_cases()
    entity_id = next(iter(world.store.state.entities))
    from_entity = run(graph_reads.read_confirmed_graph_for_entity(world.runtime, entity_id))
    assert from_entity is not None
    assert from_entity.anchor_case_id == first_id
    assert from_entity == run(graph_reads.read_confirmed_graph(world.runtime, first_id))
    assert {item.case_id for item in from_entity.cases} == {first_id, second_id}
    assert [item.entity_id for item in from_entity.entities] == [entity_id]
    from_second = run(graph_reads.read_confirmed_graph(world.runtime, second_id))
    assert (from_entity.cases, from_entity.entities, from_entity.edges) == (
        from_second.cases,
        from_second.entities,
        from_second.edges,
    )
    assert from_entity == run(graph_reads.read_confirmed_graph_for_entity(world.runtime, entity_id))


def test_entity_graph_anchor_is_created_at_then_uuid() -> None:
    world = build_world()
    entity = seed_entity(world)
    late = seed_case(world, offset_seconds=30)
    tied = [seed_case(world, offset_seconds=10), seed_case(world, offset_seconds=10)]
    earliest_tied = min(tied, key=lambda item: item.id)
    for case in (late, *tied):
        seed_link(world, case, entity)
    graph = entity_graph(world, entity)
    assert graph.anchor_case_id == earliest_tied.id
    assert graph.cases == graph_of(world, late).cases
    only_late = build_world()
    only_entity = seed_entity(only_late)
    newest = seed_case(only_late, offset_seconds=5)
    oldest = seed_case(only_late, offset_seconds=-5)
    seed_link(only_late, newest, only_entity)
    seed_link(only_late, oldest, only_entity)
    assert entity_graph(only_late, only_entity).anchor_case_id == oldest.id


def test_entity_graph_skips_expired_and_unconfirmed_supporters_when_choosing_the_anchor() -> None:
    world = build_world()
    entity = seed_entity(world)
    expired = seed_case(world, lifetime=timedelta(0), offset_seconds=-30)
    pending = seed_case(world, status=CaseStatus.NEEDS_REVIEW, offset_seconds=-20)
    live = seed_case(world, status=CaseStatus.CLOSED, offset_seconds=10)
    for case in (expired, pending, live):
        seed_link(world, case, entity)
    graph = entity_graph(world, entity)
    assert graph.anchor_case_id == live.id
    assert [item.case_id for item in graph.cases] == [live.id]
    assert graph.entities[0].supporting_case_count == 1


def test_entity_graph_follows_chains_through_other_identifiers() -> None:
    world = build_world()
    first, second, third = (seed_case(world, offset_seconds=index) for index in range(3))
    account, phone = seed_entity(world), seed_entity(world, "0912345678", EntityType.PHONE)
    seed_link(world, first, account)
    seed_link(world, second, account)
    seed_link(world, second, phone, EntityRole.CONTACT)
    seed_link(world, third, phone, EntityRole.CONTACT)
    seed_transaction(world, first, Direction.OUTGOING, 1_000_000, True)
    graph = entity_graph(world, account)
    assert [item.case_id for item in graph.cases] == [first.id, second.id, third.id]
    assert {item.entity_id for item in graph.entities} == {account.id, phone.id}
    assert graph == graph_of(world, first)
    assert entity_graph(world, phone).anchor_case_id == second.id
    assert entity_graph(world, phone).cases == graph.cases


@pytest.mark.parametrize(
    ("status", "role", "source", "lifetime"),
    [
        (CaseStatus.NEEDS_REVIEW, EntityRole.RECIPIENT, LinkSource.CONFIRMED_FIELD, timedelta(hours=1)),
        (CaseStatus.PROCESSING, EntityRole.RECIPIENT, LinkSource.TRANSACTION, timedelta(hours=1)),
        (CaseStatus.READY, EntityRole.MENTIONED, LinkSource.CONFIRMED_FIELD, timedelta(hours=1)),
        (CaseStatus.READY, EntityRole.RECIPIENT, LinkSource.EVIDENCE, timedelta(hours=1)),
        (CaseStatus.READY, EntityRole.RECIPIENT, LinkSource.CONFIRMED_FIELD, timedelta(0)),
    ],
)
def test_entity_graph_is_none_without_live_confirmed_support(
    status: CaseStatus,
    role: EntityRole,
    source: LinkSource,
    lifetime: timedelta,
) -> None:
    world = build_world()
    entity = seed_entity(world)
    seed_link(world, seed_case(world, status=status, lifetime=lifetime), entity, role, source)
    assert entity_graph(world, entity) is None


def test_entity_graph_is_none_for_unknown_entity_unlinked_entity_and_after_deletion() -> None:
    world = build_world()
    unlinked = seed_entity(world, "VCB:9")
    assert run(graph_reads.read_confirmed_graph_for_entity(world.runtime, uuid4())) is None
    assert entity_graph(world, unlinked) is None
    ready, (_, second_id), (first, second) = ready_cases()
    entity_id = next(iter(ready.store.state.entities))
    assert first.call("DELETE").status_code == 200
    assert run(graph_reads.read_confirmed_graph_for_entity(ready.runtime, entity_id)).anchor_case_id == second_id
    assert second.call("DELETE").status_code == 200
    assert run(graph_reads.read_confirmed_graph_for_entity(ready.runtime, entity_id)) is None


def test_entity_graph_becomes_none_once_every_supporting_case_expires() -> None:
    world, (_, second_id), _ = ready_cases()
    entity_id = next(iter(world.store.state.entities))
    world.clock.advance(timedelta(hours=23, minutes=59, seconds=30))
    assert run(graph_reads.read_confirmed_graph_for_entity(world.runtime, entity_id)).anchor_case_id == second_id
    world.clock.advance(timedelta(minutes=2))
    assert run(graph_reads.read_confirmed_graph_for_entity(world.runtime, entity_id)) is None


def test_entity_graph_uses_the_same_set_queries_as_the_case_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    world = build_world()
    shared = seed_entity(world)
    for index in range(6):
        case = seed_case(world, offset_seconds=index)
        seed_link(world, case, shared)
        seed_transaction(world, case, Direction.OUTGOING, 100_000, True)
    calls: dict[str, int] = {"transactions": 0, "cases": 0, "entities": 0}
    original_transactions = MemoryGraph.confirmed_transactions
    original_cases = MemoryGraph.links_for_cases
    original_entities = MemoryGraph.links_for_entities

    async def count_transactions(self, case_ids):
        calls["transactions"] += 1
        return await original_transactions(self, case_ids)

    async def count_cases(self, case_ids, criteria):
        calls["cases"] += 1
        return await original_cases(self, case_ids, criteria)

    async def count_entities(self, entity_ids, criteria):
        calls["entities"] += 1
        return await original_entities(self, entity_ids, criteria)

    monkeypatch.setattr(MemoryGraph, "confirmed_transactions", count_transactions)
    monkeypatch.setattr(MemoryGraph, "links_for_cases", count_cases)
    monkeypatch.setattr(MemoryGraph, "links_for_entities", count_entities)
    assert len(entity_graph(world, shared).cases) == 6
    assert calls == {"transactions": 1, "cases": 2, "entities": 2}


def test_component_follows_chains_of_shared_identifiers() -> None:
    world = build_world()
    first, second, third, stranger = (seed_case(world, offset_seconds=index) for index in range(4))
    account, phone, other = seed_entity(world), seed_entity(world, "0912345678", EntityType.PHONE), seed_entity(world, "VCB:1")
    seed_link(world, first, account)
    seed_link(world, second, account)
    seed_link(world, second, phone, EntityRole.CONTACT)
    seed_link(world, third, phone, EntityRole.CONTACT)
    seed_link(world, stranger, other)
    seed_transaction(world, first, Direction.OUTGOING, 1_000_000, True)
    seed_transaction(world, first, Direction.INCOMING, 300_000, True)
    seed_transaction(world, first, Direction.OUTGOING, 9_000_000, False)
    graph = graph_of(world, first)
    assert [item.case_id for item in graph.cases] == [first.id, second.id, third.id]
    assert [item.loss_vnd for item in graph.cases] == [700_000, 0, 0]
    assert {item.entity_id for item in graph.entities} == {account.id, phone.id}
    assert len(graph.edges) == 4
    assert graph.anchor_case_id == first.id
    assert graph_of(world, third).cases == graph.cases
    assert graph_of(world, third).edges == graph.edges
    assert [item.case_id for item in graph_of(world, stranger).cases] == [stranger.id]


def test_graph_is_deterministic_and_ordered() -> None:
    world = build_world()
    cases = [seed_case(world, offset_seconds=-index) for index in range(4)]
    shared = seed_entity(world)
    for case in cases:
        seed_link(world, case, shared)
    first = graph_of(world, cases[0])
    assert first == graph_of(world, cases[0])
    created = [item.created_at for item in first.cases]
    assert created == sorted(created)
    keys = [(edge.case_id, edge.entity_id, edge.role) for edge in first.edges]
    assert keys == sorted(keys)


def test_graph_uses_set_queries_instead_of_per_case_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    world = build_world()
    shared = seed_entity(world)
    cases = [seed_case(world, offset_seconds=index) for index in range(6)]
    for case in cases:
        seed_link(world, case, shared)
        seed_transaction(world, case, Direction.OUTGOING, 100_000, True)
    calls: dict[str, int] = {"transactions": 0, "cases": 0, "entities": 0}
    original_transactions = MemoryGraph.confirmed_transactions
    original_cases = MemoryGraph.links_for_cases
    original_entities = MemoryGraph.links_for_entities

    async def count_transactions(self, case_ids):
        calls["transactions"] += 1
        return await original_transactions(self, case_ids)

    async def count_cases(self, case_ids, criteria):
        calls["cases"] += 1
        return await original_cases(self, case_ids, criteria)

    async def count_entities(self, entity_ids, criteria):
        calls["entities"] += 1
        return await original_entities(self, entity_ids, criteria)

    monkeypatch.setattr(MemoryGraph, "confirmed_transactions", count_transactions)
    monkeypatch.setattr(MemoryGraph, "links_for_cases", count_cases)
    monkeypatch.setattr(MemoryGraph, "links_for_entities", count_entities)
    graph = graph_of(world, cases[0])
    assert len(graph.cases) == 6
    assert calls == {"transactions": 1, "cases": 2, "entities": 1}


def test_unconfirmed_expired_and_unknown_anchor_cases_have_no_graph() -> None:
    world = build_world()
    pending = seed_case(world, status=CaseStatus.NEEDS_REVIEW)
    expired = seed_case(world, lifetime=timedelta(0))
    assert graph_of(world, pending) is None
    assert graph_of(world, expired) is None
    assert run(graph_reads.read_confirmed_graph(world.runtime, uuid4())) is None


def test_unconfirmed_and_expired_neighbours_are_not_connected() -> None:
    world = build_world()
    anchor = seed_case(world)
    pending = seed_case(world, status=CaseStatus.NEEDS_REVIEW)
    expired = seed_case(world, lifetime=timedelta(0))
    mentioned = seed_case(world)
    shared = seed_entity(world)
    seed_link(world, anchor, shared)
    seed_link(world, pending, shared)
    seed_link(world, expired, shared)
    seed_link(world, mentioned, shared, EntityRole.MENTIONED)
    graph = graph_of(world, anchor)
    assert [item.case_id for item in graph.cases] == [anchor.id]
    assert graph.entities[0].supporting_case_count == 1


def test_manual_deletion_removes_the_case_from_graph_support_and_reconciliation() -> None:
    world, (first_id, second_id), (first, second) = ready_cases()
    assert first.call("DELETE").status_code == 200
    graph = run(graph_reads.read_confirmed_graph(world.runtime, second_id))
    assert [item.case_id for item in graph.cases] == [second_id]
    assert graph.entities[0].supporting_case_count == 1
    assert run(graph_reads.read_confirmed_graph(world.runtime, first_id)) is None
    assert find(world).supporting_case_count == 1
    assert second.call("DELETE").status_code == 200
    assert find(world) is None
    entity_ids = list(world.store.state.entities)
    reconciliation = run(graph_reads.reconcile_entity_support(world.runtime, entity_ids))
    assert reconciliation.supported == ()
    assert set(reconciliation.unsupported_entity_ids) == set(entity_ids)


def test_expiry_excludes_cases_even_before_the_cleanup_process_runs() -> None:
    client, world = build_client()
    old = create_case(client, world, "create-key-0001")
    old.reach_ready()
    world.clock.advance(timedelta(hours=23))
    young = create_case(client, world, "create-key-0002")
    young.reach_ready()
    assert find(world).supporting_case_count == 2
    world.clock.advance(timedelta(hours=1, minutes=1))
    assert find(world).supporting_case_count == 1
    graph = run(graph_reads.read_confirmed_graph(world.runtime, UUID(young.case_id)))
    assert [item.case_id for item in graph.cases] == [UUID(young.case_id)]
    assert run(graph_reads.read_confirmed_graph(world.runtime, UUID(old.case_id))) is None
    world.clock.advance(timedelta(hours=24))
    assert find(world) is None
    entity_ids = tuple(world.store.state.entities)
    reconciliation = run(graph_reads.reconcile_entity_support(world.runtime, entity_ids))
    assert set(reconciliation.unsupported_entity_ids) == set(entity_ids)
    assert world.store.state.cases


def test_reconciliation_after_deletion_reports_remaining_support_and_orphans() -> None:
    world = build_world()
    kept, gone = seed_case(world), seed_case(world)
    shared, orphan = seed_entity(world), seed_entity(world, "VCB:2")
    seed_link(world, kept, shared)
    seed_link(world, gone, shared)
    seed_link(world, gone, orphan)
    deletion = run(delete_case_use_case(world, gone.id))
    assert set(deletion.affected_entity_ids) == {shared.id, orphan.id}
    reconciliation = run(graph_reads.reconcile_entity_support(world.runtime, list(deletion.affected_entity_ids)))
    assert [(item.entity_id, item.supporting_case_count) for item in reconciliation.supported] == [(shared.id, 1)]
    assert reconciliation.unsupported_entity_ids == (orphan.id,)
    unknown = uuid4()
    again = run(graph_reads.reconcile_entity_support(world.runtime, [shared.id, shared.id, unknown]))
    assert [item.entity_id for item in again.supported] == [shared.id]
    assert again.unsupported_entity_ids == (unknown,)


async def delete_case_use_case(world: World, case_id: UUID):
    from app.features.casework.application import delete_case

    async with world.runtime.transaction() as repos:
        return await delete_case.purge_case(repos, world.runtime.storage, case_id)


def test_get_entity_support_by_id() -> None:
    world = build_world()
    entity = seed_entity(world)
    seed_link(world, seed_case(world), entity)
    support = run(graph_reads.read_entity_support(world.runtime, entity.id))
    assert (support.entity_id, support.supporting_case_count, support.recipient_case_count) == (entity.id, 1, 1)
    assert run(graph_reads.read_entity_support(world.runtime, uuid4())) is None


def walk_dto_values(value: object) -> list[object]:
    collected = [value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        for field in dataclasses.fields(value):
            collected.extend(walk_dto_values(getattr(value, field.name)))
    elif isinstance(value, tuple):
        for item in value:
            collected.extend(walk_dto_values(item))
    return collected


def test_returned_dtos_are_immutable_and_expose_no_sensitive_or_model_fields() -> None:
    world, (first_id, _), _ = ready_cases()
    graph = run(graph_reads.read_confirmed_graph(world.runtime, first_id))
    support = find(world)
    reconciliation = run(graph_reads.reconcile_entity_support(world.runtime, [support.entity_id]))
    entity_graph_dto = run(graph_reads.read_confirmed_graph_for_entity(world.runtime, support.entity_id))
    for root in (graph, support, reconciliation, entity_graph_dto):
        for value in walk_dto_values(root):
            assert not isinstance(value, list | dict | set | bytes | bytearray)
            if dataclasses.is_dataclass(value):
                assert value.__dataclass_params__.frozen
                assert not {field.name for field in dataclasses.fields(value)} & FORBIDDEN_FIELD_NAMES
        rendered = repr(root)
        assert "970412345678" not in rendered and "Nguyen" not in rendered
        assert "0912" not in rendered and "gv_case_" not in rendered
    with pytest.raises(dataclasses.FrozenInstanceError):
        support.supporting_case_count = 99


def test_facade_functions_call_the_same_use_cases_through_the_standalone_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, (first_id, _), _ = ready_cases()
    patch_standalone(monkeypatch, world)
    support = run(facade.find_confirmed_bank_account(fake_fingerprint(ACCOUNT_KEY)))
    assert support.supporting_case_count == 2
    assert run(facade.get_confirmed_entity_support(support.entity_id)) == support
    graph = run(facade.get_confirmed_graph(first_id))
    assert len(graph.cases) == 2
    assert run(facade.get_confirmed_graph_for_entity(support.entity_id)) == graph
    assert run(facade.get_confirmed_graph_for_entity(uuid4())) is None
    reconciliation = run(facade.reconcile_entity_support([support.entity_id]))
    assert reconciliation.supported == (support,)
    assert run(facade.find_confirmed_bank_account(fake_fingerprint("VCB:404"))) is None


def test_public_api_exports_only_contract_dtos_and_application_functions() -> None:
    for name in (
        "find_confirmed_bank_account",
        "get_confirmed_entity_support",
        "get_confirmed_graph",
        "get_confirmed_graph_for_entity",
        "reconcile_entity_support",
    ):
        assert name in casework_api.__all__
        function = getattr(casework_api, name)
        assert asyncio.iscoroutinefunction(function)
        hints = typing.get_type_hints(function)
        for hint in hints.values():
            for member in typing.get_args(hint) or (hint,):
                module = getattr(member, "__module__", "builtins")
                assert module in {"builtins", "uuid", "collections.abc", "typing", contracts.__name__}, (name, hint)
    for name in casework_api.__all__:
        exported = getattr(casework_api, name)
        assert dataclasses.is_dataclass(exported) or asyncio.iscoroutinefunction(exported), name
    tree = ast.parse((FEATURE_ROOT / "api.py").read_text(encoding="utf-8"))
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert all(
        module == "app.features.casework.contracts"
        or (module or "").startswith("app.features.casework.application")
        for module in modules
    )


def test_new_sources_do_not_touch_risk_registry_data_or_sensitive_columns() -> None:
    for relative in ("application/graph_reads.py", "infrastructure/repositories/graph.py", "domain/support.py"):
        source = (FEATURE_ROOT / relative).read_text(encoding="utf-8")
        assert "risk_flags" not in source and "appeals" not in source and "access_token_hash" not in source
        assert "app.features.risk_registry" not in source and "app.features.investigation" not in source


def test_sql_graph_statements_compile_and_filter_on_confirmed_support() -> None:
    from app.features.casework.domain.support import support_criteria
    from app.features.casework.tests.fakes import START

    session = RecordingSession()
    repository = SqlGraphRepository(session)  # type: ignore[arg-type]
    criteria = support_criteria(START)
    ids = [uuid4(), uuid4()]

    async def scenario() -> None:
        assert await repository.find_entity(EntityType.BANK_ACCOUNT, b"f" * 32) is None
        assert await repository.cases_by_ids(ids) == []
        assert await repository.links_for_entities(ids, criteria) == []
        assert await repository.links_for_cases(ids, criteria) == []
        assert await repository.confirmed_transactions(ids) == []
        assert await repository.links_for_entities([], criteria) == []
        assert await repository.cases_by_ids([]) == []

    asyncio.run(scenario())
    statements = session.statements
    assert len(statements) == 5
    links = [item for item in statements if item.startswith("SELECT case_entities.case_id")]
    assert len(links) == 2
    for statement in links:
        assert "JOIN cases ON cases.id = case_entities.case_id" in statement
        assert "cases.status IN" in statement and "cases.expires_at >" in statement
        assert "case_entities.role IN" in statement and "case_entities.source_type IN" in statement
        assert "fingerprint" not in statement
    assert "transactions.is_confirmed IS true" in statements[4]
    assert not any("risk_flags" in item or "appeals" in item for item in statements)
