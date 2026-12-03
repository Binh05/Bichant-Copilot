import asyncio
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import AppException
from app.features.risk_registry import api
from app.features.risk_registry.application import facade
from app.features.risk_registry.contracts import (
    CreateRiskFlagCommand,
    FlagDecisionCommand,
    RequestIdempotency,
    RiskFlagCursor,
    RiskFlagDto,
)
from app.features.risk_registry.domain.records import FlagStatus
from app.features.risk_registry.tests.fakes import World, build_world
from app.features.risk_registry.tests.support import (
    COMPONENT,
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


def idem(key: str = "create-flag-0001") -> RequestIdempotency:
    return RequestIdempotency(key=key, principal="staff-demo", method="POST", path="/api/v1/console/risk-flags")


def create_command(entity_id: UUID, **overrides: Any) -> CreateRiskFlagCommand:
    values: dict[str, Any] = {
        "entity_id": entity_id,
        "risk_level": "high",
        "reason_codes": ["MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"],
        "expires_at": None,
        "component_version": COMPONENT,
        "current_component_version": COMPONENT,
        "requested_by": REVIEWER,
    }
    values.update(overrides)
    return CreateRiskFlagCommand(**values)


def decision(flag: RiskFlagDto, *, note: str | None = None, if_match: str | None = "default", reviewer: str = REVIEWER) -> FlagDecisionCommand:
    return FlagDecisionCommand(
        flag_id=flag.flag_id,
        if_match=flag.etag if if_match == "default" else if_match,
        reviewer=reviewer,
        note=note,
    )


def expect_error(code: str, call: Any) -> AppException:
    with pytest.raises(AppException) as raised:
        run(call())
    assert raised.value.code.value == code, raised.value.code
    return raised.value


def make_flag(world: World, supporting: int = 3, recipients: int | None = None, **overrides: Any) -> tuple[UUID, RiskFlagDto]:
    entity_id = world.support.register_account(
        f"VCB:{uuid4().int % 10**12:012d}", supporting=supporting, recipients=supporting if recipients is None else recipients
    )
    flag = run(api.create_risk_flag(create_command(entity_id, **overrides), idem(f"create-{entity_id.hex[:12]}")))
    return entity_id, flag


def test_create_computes_support_from_casework_and_starts_pending(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT, supporting=4, recipients=3)
    flag = run(api.create_risk_flag(create_command(entity_id), idem()))
    assert flag.status == "pending"
    assert flag.supporting_case_count == 4
    assert flag.approved_by is None and flag.approved_at is None
    assert flag.reviewed_by is None
    assert flag.reason_codes == ("MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT")
    assert flag.version == 1 and flag.etag == '"1"'
    assert world.store.entity_locks == [entity_id]
    assert world.store.state.flags[flag.flag_id].supporting_case_count == 4


def test_create_ignores_stale_client_view_of_support(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT, supporting=5, recipients=5)
    world.support.set_support(entity_id, 2, 2)
    flag = run(api.create_risk_flag(create_command(entity_id), idem()))
    assert flag.supporting_case_count == 2


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"risk_level": "critical"}, "risk_level"),
        ({"risk_level": "unknown"}, "risk_level"),
        ({"reason_codes": []}, "reason_codes"),
        ({"reason_codes": ["safe"]}, "reason_codes"),
        ({"reason_codes": ["MULTIPLE_REPORTS", "VICTIM_NAME"]}, "reason_codes"),
        ({"expires_at": "past"}, "expires_at"),
        ({"component_version": "abc"}, "component_version"),
        ({"component_version": "sha256:" + "A" * 64, "current_component_version": "sha256:" + "A" * 64}, "component_version"),
        ({"current_component_version": "nope"}, "component_version"),
    ],
)
def test_create_validation_errors(world: World, overrides: dict[str, Any], field: str) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    if overrides.get("expires_at") == "past":
        overrides = {"expires_at": world.clock() - timedelta(seconds=1)}
    error = expect_error("VALIDATION_ERROR", lambda: api.create_risk_flag(create_command(entity_id, **overrides), idem()))
    assert error.details[0].field == field
    assert world.store.state.flags == {}


def test_create_rejects_stale_component(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    command = create_command(entity_id, current_component_version="sha256:" + "b" * 64)
    expect_error("STALE_COMPONENT", lambda: api.create_risk_flag(command, idem()))
    assert world.store.state.flags == {}


def test_create_requires_live_support(world: World) -> None:
    unsupported = world.support.register_account(NORMALIZED_ACCOUNT, supporting=0)
    error = expect_error("VALIDATION_ERROR", lambda: api.create_risk_flag(create_command(unsupported), idem()))
    assert error.details[0].code == "NO_SUPPORTING_CASES"
    expect_error("VALIDATION_ERROR", lambda: api.create_risk_flag(create_command(uuid4()), idem("create-flag-0002")))


def test_create_rejects_reason_codes_that_live_support_does_not_back(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT, supporting=1, recipients=1)
    error = expect_error("VALIDATION_ERROR", lambda: api.create_risk_flag(create_command(entity_id), idem()))
    assert error.details[0].code == "REASON_CODE_UNSUPPORTED"
    ok = run(api.create_risk_flag(create_command(entity_id, reason_codes=["RECENT_REPORTS"]), idem("create-flag-0002")))
    assert ok.reason_codes == ("RECENT_REPORTS",)


def test_duplicate_active_flag_is_rejected_but_closed_or_expired_ones_do_not_block(world: World) -> None:
    entity_id, first = make_flag(world)
    expect_error("ACTIVE_RISK_FLAG_EXISTS", lambda: api.create_risk_flag(create_command(entity_id), idem("create-flag-0002")))
    approved = run(api.approve_risk_flag(decision(first)))
    expect_error("ACTIVE_RISK_FLAG_EXISTS", lambda: api.create_risk_flag(create_command(entity_id), idem("create-flag-0003")))
    run(api.revoke_risk_flag(decision(approved, note="no longer valid")))
    second = run(api.create_risk_flag(create_command(entity_id), idem("create-flag-0004")))
    assert second.flag_id != first.flag_id
    rejected = run(api.reject_risk_flag(decision(second, note="weak")))
    assert rejected.status == "rejected"
    run(api.create_risk_flag(create_command(entity_id), idem("create-flag-0005")))

    expiring_entity, pending = make_flag(world, expires_at=world.clock() + timedelta(days=1))
    run(api.approve_risk_flag(decision(pending)))
    world.clock.advance(timedelta(days=2))
    renewed = run(api.create_risk_flag(create_command(expiring_entity), idem("create-flag-0006")))
    assert renewed.status == "pending"


def test_create_is_idempotent_and_replay_survives_state_changes(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    first = run(api.create_risk_flag(create_command(entity_id), idem()))
    approved = run(api.approve_risk_flag(decision(first)))
    replay = run(api.create_risk_flag(create_command(entity_id), idem()))
    assert replay == first
    assert replay.status == "pending" and approved.status == "approved"
    assert len(world.store.state.flags) == 1


def test_create_same_key_with_different_payload_conflicts(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    run(api.create_risk_flag(create_command(entity_id), idem()))
    expect_error(
        "IDEMPOTENCY_KEY_REUSED",
        lambda: api.create_risk_flag(create_command(entity_id, risk_level="low"), idem()),
    )
    assert len(world.store.state.flags) == 1


def test_idempotency_scope_includes_principal(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    run(api.create_risk_flag(create_command(entity_id), idem()))
    other = RequestIdempotency(key="create-flag-0001", principal="staff-other", method="POST", path="/api/v1/console/risk-flags")
    expect_error("ACTIVE_RISK_FLAG_EXISTS", lambda: api.create_risk_flag(create_command(entity_id), other))


def test_approve_uses_principal_argument_live_support_and_bumps_version(world: World) -> None:
    entity_id, flag = make_flag(world, supporting=3)
    world.support.set_support(entity_id, 5, 4)
    approved = run(api.approve_risk_flag(decision(flag, note="  đã đối chiếu  ", reviewer="staff-alice")))
    assert approved.status == "approved"
    assert approved.approved_by == approved.reviewed_by == "staff-alice"
    assert approved.approved_at == approved.reviewed_at == world.clock()
    assert approved.supporting_case_count == 5
    assert approved.review_note == "đã đối chiếu"
    assert approved.version == flag.version + 1 and approved.etag != flag.etag


def test_approve_requires_if_match_and_current_version(world: World) -> None:
    _, flag = make_flag(world)
    missing = expect_error("INVALID_REQUEST", lambda: api.approve_risk_flag(decision(flag, if_match=None)))
    assert missing.details[0].field == "If-Match"
    expect_error("INVALID_REQUEST", lambda: api.approve_risk_flag(decision(flag, if_match="  ")))
    expect_error("STALE_RESOURCE", lambda: api.approve_risk_flag(decision(flag, if_match='"99"')))
    expect_error("STALE_RESOURCE", lambda: api.approve_risk_flag(decision(flag, if_match="1")))
    assert world.store.state.flags[flag.flag_id].status is FlagStatus.PENDING
    assert run(api.approve_risk_flag(decision(flag, if_match='W/"1"'))).status == "approved"


def test_approve_unknown_flag_and_invalid_reviewer(world: World) -> None:
    _, flag = make_flag(world)
    expect_error("RESOURCE_NOT_FOUND", lambda: api.approve_risk_flag(replace(decision(flag), flag_id=uuid4())))
    error = expect_error("VALIDATION_ERROR", lambda: api.approve_risk_flag(decision(flag, reviewer="bad reviewer")))
    assert error.details[0].field == "reviewer"
    expect_error("VALIDATION_ERROR", lambda: api.approve_risk_flag(decision(flag, note="x" * 1001)))


def test_approve_only_from_pending(world: World) -> None:
    _, flag = make_flag(world)
    approved = run(api.approve_risk_flag(decision(flag)))
    again = expect_error("INVALID_CASE_STATE", lambda: api.approve_risk_flag(decision(approved)))
    assert again.details[0].code == "FLAG_NOT_PENDING"
    _, other = make_flag(world)
    rejected = run(api.reject_risk_flag(decision(other, note="weak")))
    expect_error("INVALID_CASE_STATE", lambda: api.approve_risk_flag(decision(rejected)))


def test_approve_needs_live_support_entity_and_valid_expiry(world: World) -> None:
    entity_id, flag = make_flag(world)
    world.support.set_support(entity_id, 0)
    error = expect_error("VALIDATION_ERROR", lambda: api.approve_risk_flag(decision(flag)))
    assert error.details[0].code == "NO_SUPPORTING_CASES"
    world.support.drop_entity(entity_id)
    expect_error("VALIDATION_ERROR", lambda: api.approve_risk_flag(decision(flag)))
    assert world.store.state.flags[flag.flag_id].status is FlagStatus.PENDING

    _, expiring = make_flag(world, expires_at=world.clock() + timedelta(hours=1))
    world.clock.advance(timedelta(hours=2))
    late = expect_error("VALIDATION_ERROR", lambda: api.approve_risk_flag(decision(expiring)))
    assert late.details[0].code == "EXPIRY_NOT_IN_FUTURE"


def test_approve_rechecks_reason_codes_against_live_support(world: World) -> None:
    entity_id, flag = make_flag(world, supporting=3)
    world.support.set_support(entity_id, 1, 1)
    error = expect_error("VALIDATION_ERROR", lambda: api.approve_risk_flag(decision(flag)))
    assert error.details[0].code == "REASON_CODE_UNSUPPORTED"


def test_reject_requires_reason_and_pending_state(world: World) -> None:
    _, flag = make_flag(world)
    expect_error("VALIDATION_ERROR", lambda: api.reject_risk_flag(decision(flag, note=None)))
    expect_error("VALIDATION_ERROR", lambda: api.reject_risk_flag(decision(flag, note="   ")))
    expect_error("STALE_RESOURCE", lambda: api.reject_risk_flag(decision(flag, note="x", if_match='"2"')))
    expect_error("INVALID_REQUEST", lambda: api.reject_risk_flag(decision(flag, note="x", if_match=None)))
    rejected = run(api.reject_risk_flag(decision(flag, note="Không đủ căn cứ", reviewer="staff-bob")))
    assert rejected.status == "rejected"
    assert rejected.review_note == "Không đủ căn cứ" and rejected.reviewed_by == "staff-bob"
    assert rejected.approved_by is None and rejected.approved_at is None
    expect_error("INVALID_CASE_STATE", lambda: api.reject_risk_flag(decision(rejected, note="again")))
    expect_error("INVALID_CASE_STATE", lambda: api.revoke_risk_flag(decision(rejected, note="again")))


def test_revoke_only_from_approved_and_needs_reason(world: World) -> None:
    _, flag = make_flag(world)
    expect_error("INVALID_CASE_STATE", lambda: api.revoke_risk_flag(decision(flag, note="too early")))
    approved = run(api.approve_risk_flag(decision(flag)))
    expect_error("VALIDATION_ERROR", lambda: api.revoke_risk_flag(decision(approved, note=None)))
    expect_error("STALE_RESOURCE", lambda: api.revoke_risk_flag(decision(approved, note="x", if_match=flag.etag)))
    expect_error("INVALID_REQUEST", lambda: api.revoke_risk_flag(decision(approved, note="x", if_match=None)))
    revoked = run(api.revoke_risk_flag(decision(approved, note="Khiếu nại hợp lệ")))
    assert revoked.status == "revoked"
    assert revoked.approved_at == approved.approved_at
    assert revoked.review_note == "Khiếu nại hợp lệ"
    expect_error("INVALID_CASE_STATE", lambda: api.revoke_risk_flag(decision(revoked, note="again")))


def test_list_filters_orders_and_paginates(world: World) -> None:
    flags: list[RiskFlagDto] = []
    for index in range(5):
        world.clock.advance(timedelta(minutes=1))
        level = "low" if index % 2 else "high"
        flags.append(make_flag(world, risk_level=level)[1])
    run(api.approve_risk_flag(decision(flags[0])))
    page = run(api.list_risk_flags(limit=2))
    assert [item.flag_id for item in page.items] == [flags[4].flag_id, flags[3].flag_id]
    assert page.next_cursor == RiskFlagCursor(created_at=flags[3].created_at, flag_id=flags[3].flag_id)
    second = run(api.list_risk_flags(limit=2, after=page.next_cursor))
    assert [item.flag_id for item in second.items] == [flags[2].flag_id, flags[1].flag_id]
    last = run(api.list_risk_flags(limit=2, after=second.next_cursor))
    assert [item.flag_id for item in last.items] == [flags[0].flag_id] and last.next_cursor is None
    assert [item.flag_id for item in run(api.list_risk_flags(status="approved")).items] == [flags[0].flag_id]
    assert {item.risk_level for item in run(api.list_risk_flags(risk_level="low")).items} == {"low"}
    for bad in ({"status": "safe"}, {"risk_level": "critical"}, {"limit": 0}, {"limit": 101}):
        expect_error("VALIDATION_ERROR", lambda bad=bad: api.list_risk_flags(**bad))


def test_flag_dto_contains_no_account_material() -> None:
    exposed = set(RiskFlagDto.__dataclass_fields__)
    assert exposed.isdisjoint({"fingerprint", "account_number", "masked_value", "contact_email", "statement"})


def test_unexpected_gateway_failure_is_not_swallowed(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    world.support.fail = RuntimeError("casework exploded")
    with pytest.raises(RuntimeError):
        run(api.create_risk_flag(create_command(entity_id), idem()))
    assert world.store.state.flags == {}
    assert world.store.state.idempotency == {}


def test_seeded_pending_flag_cannot_be_forged_public(world: World) -> None:
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    pending = seed_flag(world, entity_id, status=FlagStatus.PENDING)
    check = run(api.check_recipient_account("9704 1234 5678", "vcb"))
    assert check.decision == "no_match" and pending.approved_at is None
