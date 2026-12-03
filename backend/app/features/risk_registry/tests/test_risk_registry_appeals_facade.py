import asyncio
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import AppException
from app.features.risk_registry import api
from app.features.risk_registry.application import facade
from app.features.risk_registry.contracts import (
    AppealCursor,
    AppealDecisionCommand,
    AppealDto,
    RiskFlagDto,
)
from app.features.risk_registry.domain.records import Appeal, AppealStatus, FlagStatus
from app.features.risk_registry.tests.fakes import World, build_world
from app.features.risk_registry.tests.support import (
    NORMALIZED_ACCOUNT,
    REVIEWER,
    seed_flag,
)


def run(awaitable: Any) -> Any:
    return asyncio.run(awaitable)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    current = build_world()

    @asynccontextmanager
    async def standalone():
        yield current.runtime

    monkeypatch.setattr(facade, "standalone_runtime", standalone)
    yield current


def expect_error(code: str, call: Any) -> AppException:
    with pytest.raises(AppException) as raised:
        run(call())
    assert raised.value.code.value == code, raised.value.code
    return raised.value


def seed_appeal(world: World, flag_id: UUID, *, offset: int = 0, receipt: str | None = None) -> Appeal:
    now = world.clock() + timedelta(seconds=offset)
    appeal = Appeal(
        id=uuid4(),
        risk_flag_id=flag_id,
        receipt=receipt or f"GV-APL-{uuid4().hex[:8].upper()}",
        contact_email="owner@example.com",
        statement="Tôi là chủ tài khoản và đề nghị xem xét lại.",
        status=AppealStatus.OPEN,
        resolution_note=None,
        created_at=now,
        updated_at=now,
        resolved_at=None,
        version=1,
    )
    world.store.state.appeals[appeal.id] = appeal
    return appeal


def command(appeal: Appeal | AppealDto, *, note: str | None = "Đã xác minh", if_match: str | None = "default", reviewer: str = REVIEWER) -> AppealDecisionCommand:
    appeal_id = appeal.id if isinstance(appeal, Appeal) else appeal.appeal_id
    version = appeal.version
    return AppealDecisionCommand(
        appeal_id=appeal_id,
        if_match=f'"{version}"' if if_match == "default" else if_match,
        reviewer=reviewer,
        resolution_note=note,
    )


def approved_flag(world: World) -> tuple[UUID, Any]:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    return entity_id, seed_flag(world, entity_id)


def test_resolve_marks_appeal_resolved_and_revokes_flag_atomically(world: World) -> None:
    entity_id, flag = approved_flag(world)
    appeal = seed_appeal(world, flag.id)
    assert run(api.check_recipient_account("970412345678", "VCB")).decision == "warn"
    result = run(api.resolve_appeal_and_revoke_flag(command(appeal, reviewer="staff-carol")))
    assert result.appeal.status == "resolved"
    assert result.appeal.resolved_at == world.clock()
    assert result.appeal.resolution_note == "Đã xác minh"
    assert result.appeal.version == 2
    assert result.flag is not None and result.flag.status == "revoked"
    assert result.flag.reviewed_by == "staff-carol"
    assert world.store.state.flags[flag.id].status is FlagStatus.REVOKED
    assert world.store.state.appeals[appeal.id].status is AppealStatus.RESOLVED
    assert run(api.check_recipient_account("970412345678", "VCB")).decision == "no_match"
    assert entity_id in world.support.counts


def test_resolve_rolls_back_appeal_when_flag_revoke_fails(world: World) -> None:
    _, flag = approved_flag(world)
    appeal = seed_appeal(world, flag.id)
    world.store.fail_flag_saves_after = 0
    expect_error("DATABASE_UNAVAILABLE", lambda: api.resolve_appeal_and_revoke_flag(command(appeal)))
    assert world.store.state.appeals[appeal.id].status is AppealStatus.OPEN
    assert world.store.state.appeals[appeal.id].version == 1
    assert world.store.state.flags[flag.id].status is FlagStatus.APPROVED


def test_resolve_leaves_already_revoked_flag_untouched(world: World) -> None:
    entity_id, _ = approved_flag(world)
    revoked = seed_flag(world, entity_id, status=FlagStatus.REVOKED)
    appeal = seed_appeal(world, revoked.id)
    result = run(api.resolve_appeal_and_revoke_flag(command(appeal)))
    assert result.appeal.status == "resolved"
    assert result.flag is not None and result.flag.status == "revoked"
    assert result.flag.version == revoked.version


def test_resolve_validation_state_and_version_checks(world: World) -> None:
    _, flag = approved_flag(world)
    appeal = seed_appeal(world, flag.id)
    expect_error("INVALID_REQUEST", lambda: api.resolve_appeal_and_revoke_flag(command(appeal, if_match=None)))
    expect_error("STALE_RESOURCE", lambda: api.resolve_appeal_and_revoke_flag(command(appeal, if_match='"7"')))
    expect_error("VALIDATION_ERROR", lambda: api.resolve_appeal_and_revoke_flag(command(appeal, note=None)))
    expect_error("VALIDATION_ERROR", lambda: api.resolve_appeal_and_revoke_flag(command(appeal, note="  ")))
    expect_error("VALIDATION_ERROR", lambda: api.resolve_appeal_and_revoke_flag(command(appeal, reviewer="bad reviewer")))
    missing = AppealDecisionCommand(appeal_id=uuid4(), if_match='"1"', reviewer=REVIEWER, resolution_note="x")
    expect_error("RESOURCE_NOT_FOUND", lambda: api.resolve_appeal_and_revoke_flag(missing))
    assert world.store.state.flags[flag.id].status is FlagStatus.APPROVED
    done = run(api.resolve_appeal_and_revoke_flag(command(appeal))).appeal
    again = expect_error("INVALID_CASE_STATE", lambda: api.resolve_appeal_and_revoke_flag(command(done)))
    assert again.details[0].code == "APPEAL_NOT_OPEN"
    expect_error("INVALID_CASE_STATE", lambda: api.reject_appeal_keep_flag(command(done)))


def test_reject_keeps_flag_public(world: World) -> None:
    _, flag = approved_flag(world)
    appeal = seed_appeal(world, flag.id)
    rejected = run(api.reject_appeal_keep_flag(command(appeal, note="Báo cáo vẫn còn hiệu lực")))
    assert rejected.status == "rejected"
    assert rejected.resolved_at == world.clock() and rejected.version == 2
    assert world.store.state.flags[flag.id].status is FlagStatus.APPROVED
    assert world.store.state.flags[flag.id].version == flag.version
    assert run(api.check_recipient_account("970412345678", "VCB")).decision == "warn"
    expect_error("INVALID_CASE_STATE", lambda: api.resolve_appeal_and_revoke_flag(command(rejected)))


def test_reject_validation_and_version_checks(world: World) -> None:
    _, flag = approved_flag(world)
    appeal = seed_appeal(world, flag.id)
    expect_error("INVALID_REQUEST", lambda: api.reject_appeal_keep_flag(command(appeal, if_match=None)))
    expect_error("STALE_RESOURCE", lambda: api.reject_appeal_keep_flag(command(appeal, if_match='"3"')))
    expect_error("VALIDATION_ERROR", lambda: api.reject_appeal_keep_flag(command(appeal, note=None)))
    unknown = AppealDecisionCommand(appeal_id=uuid4(), if_match='"1"', reviewer=REVIEWER, resolution_note="x")
    expect_error("RESOURCE_NOT_FOUND", lambda: api.reject_appeal_keep_flag(unknown))
    assert world.store.state.appeals[appeal.id].status is AppealStatus.OPEN


def test_list_appeals_filters_orders_and_paginates(world: World) -> None:
    _, flag = approved_flag(world)
    appeals = [seed_appeal(world, flag.id, offset=index) for index in range(5)]
    run(api.reject_appeal_keep_flag(command(appeals[1])))
    page = run(api.list_appeals_for_review(limit=2))
    assert [item.appeal_id for item in page.items] == [appeals[0].id, appeals[1].id]
    assert page.next_cursor == AppealCursor(created_at=appeals[1].created_at, appeal_id=appeals[1].id)
    second = run(api.list_appeals_for_review(limit=2, after=page.next_cursor))
    assert [item.appeal_id for item in second.items] == [appeals[2].id, appeals[3].id]
    last = run(api.list_appeals_for_review(limit=2, after=second.next_cursor))
    assert [item.appeal_id for item in last.items] == [appeals[4].id] and last.next_cursor is None
    open_only = run(api.list_appeals_for_review(status="open", limit=10))
    assert {item.status for item in open_only.items} == {"open"} and len(open_only.items) == 4
    assert [item.appeal_id for item in run(api.list_appeals_for_review(status="rejected")).items] == [appeals[1].id]
    first = page.items[0]
    assert first.contact_email == "owner@example.com" and first.etag == '"1"'
    for bad in ({"status": "closed"}, {"limit": 0}, {"limit": 101}):
        expect_error("VALIDATION_ERROR", lambda bad=bad: api.list_appeals_for_review(**bad))


def test_reconcile_revokes_approved_flags_without_support(world: World) -> None:
    lost_entity, lost = approved_flag(world)
    kept_entity = world.support.register_account("ACB:111122223333")
    kept = seed_flag(world, kept_entity)
    pending_entity = world.support.register_account("MB:555566667777")
    pending = seed_flag(world, pending_entity, status=FlagStatus.PENDING)
    world.support.set_support(lost_entity, 0)
    world.support.set_support(pending_entity, 0)
    result = run(api.reconcile_deleted_entities([lost_entity, kept_entity, pending_entity, lost_entity]))
    assert result.revoked_flag_ids == (lost.id,)
    assert result.orphan_entity_ids == ()
    revoked = world.store.state.flags[lost.id]
    assert revoked.status is FlagStatus.REVOKED
    assert revoked.reviewed_by == "system:support-reconciliation"
    assert world.store.state.flags[kept.id].status is FlagStatus.APPROVED
    assert world.store.state.flags[pending.id].status is FlagStatus.PENDING
    assert run(api.check_recipient_account("970412345678", "VCB")).decision == "no_match"


def test_reconcile_reports_orphans_only_for_entities_without_any_flag(world: World) -> None:
    with_flag = world.support.register_account(NORMALIZED_ACCOUNT)
    seed_flag(world, with_flag, status=FlagStatus.REJECTED)
    bare = world.support.register_account("ACB:111122223333")
    deleted = uuid4()
    supported = world.support.register_account("MB:555566667777")
    world.support.set_support(with_flag, 0)
    world.support.set_support(bare, 0)
    result = run(api.reconcile_deleted_entities([with_flag, bare, deleted, supported]))
    assert set(result.orphan_entity_ids) == {bare, deleted}
    assert result.revoked_flag_ids == ()


def test_reconcile_with_nothing_unsupported_or_empty_input_is_a_noop(world: World) -> None:
    entity_id, flag = approved_flag(world)
    commits = world.store.commits
    assert run(api.reconcile_deleted_entities([])).orphan_entity_ids == ()
    result = run(api.reconcile_deleted_entities([entity_id]))
    assert result.revoked_flag_ids == () and result.orphan_entity_ids == ()
    assert world.store.state.flags[flag.id].status is FlagStatus.APPROVED
    assert world.store.commits == commits


def test_reconcile_handles_more_than_one_chunk(world: World) -> None:
    ids = [uuid4() for _ in range(1203)]
    result = run(api.reconcile_deleted_entities(ids))
    assert set(result.orphan_entity_ids) == set(ids)


def test_reconcile_is_idempotent(world: World) -> None:
    entity_id, flag = approved_flag(world)
    world.support.set_support(entity_id, 0)
    first = run(api.reconcile_deleted_entities([entity_id]))
    second = run(api.reconcile_deleted_entities([entity_id]))
    assert first.revoked_flag_ids == (flag.id,)
    assert second.revoked_flag_ids == () and second.orphan_entity_ids == ()
    assert world.store.state.flags[flag.id].version == 2


def test_resolution_result_types_are_dtos_only(world: World) -> None:
    _, flag = approved_flag(world)
    appeal = seed_appeal(world, flag.id)
    result = run(api.resolve_appeal_and_revoke_flag(command(appeal)))
    assert isinstance(result.appeal, AppealDto) and isinstance(result.flag, RiskFlagDto)
