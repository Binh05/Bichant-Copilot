import asyncio
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from giovang_agent.schemas import Bank, PlanItem

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.derived_data import sync_action_drafts
from app.features.casework.domain.action_plan import ActionDraft, SourceRefValue
from app.features.casework.domain.reader_notes import CLAIMED_RECEIPT, ReaderNote
from app.features.casework.domain.records import ActionItem, Transaction
from app.features.casework.domain.states import ActionStatus, CaseStatus, Direction
from app.features.casework.infrastructure.agent_plan import (
    LibraryActionPlanner,
    agent_bank,
    drafts_from_plan,
)
from app.features.casework.tests.fakes import World, build_world
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_app,
    build_client,
    create_case,
    error_code,
    png_bytes,
    vision_output,
)

VN = timezone(timedelta(hours=7))
PLAN_CLOCK = datetime(2026, 11, 29, 15, 0, tzinfo=VN)
GOLDEN_DEADLINE = datetime(2026, 11, 29, 15, 18, tzinfo=VN)
LAN_TRANSFERS = (
    ("outgoing", 200_000, "2026-11-29T14:10:00+07:00", "FT0001"),
    ("incoming", 260_000, "2026-11-29T14:20:00+07:00", "FT0002"),
    ("outgoing", 1_500_000, "2026-11-29T14:30:00+07:00", "FT0003"),
    ("outgoing", 5_000_000, "2026-11-29T14:48:00+07:00", "FT0004"),
)
CORE_CODES = ["stop_transfers", "call_bank_hotline:VCB", "keep_evidence", "report_police"]
SOURCE_KEYS = {"org", "label", "title", "url", "published"}
CLAIMED_NOTE = ReaderNote(CLAIMED_RECEIPT, 12_000_000)


def transaction(
    direction: Direction,
    amount: int,
    hour: int,
    minute: int,
    *,
    bank: str | None = "VCB",
    confirmed: bool = True,
) -> Transaction:
    moment = datetime(2026, 11, 29, hour, minute, tzinfo=VN)
    return Transaction(
        id=uuid4(),
        case_id=uuid4(),
        evidence_id=None,
        counterparty_entity_id=None,
        direction=direction,
        amount_vnd=amount,
        occurred_at=moment,
        transaction_code=None,
        bank_name=bank,
        counterparty_name=None,
        is_confirmed=confirmed,
        created_at=moment,
        updated_at=moment,
        version=1,
    )


def lan_transactions(bank: str | None = "VCB") -> list[Transaction]:
    return [
        transaction(Direction.OUTGOING, 200_000, 14, 10, bank=bank),
        transaction(Direction.INCOMING, 260_000, 14, 20, bank=bank),
        transaction(Direction.OUTGOING, 1_500_000, 14, 30, bank=bank),
        transaction(Direction.OUTGOING, 5_000_000, 14, 48, bank=bank),
    ]


def plan(
    transactions: Sequence[Transaction],
    *,
    claimed_receipt: bool = False,
    now: datetime = PLAN_CLOCK,
) -> list[ActionDraft]:
    return LibraryActionPlanner().default_plan(transactions, claimed_receipt=claimed_receipt, now=now)


def by_code(drafts: Sequence[ActionDraft]) -> dict[str, ActionDraft]:
    return {draft.rule_code: draft for draft in drafts}


def test_lan_case_gets_the_four_core_actions_with_sources_and_golden_hour_deadlines() -> None:
    drafts = plan(lan_transactions())
    assert [draft.rule_code for draft in drafts] == CORE_CODES
    assert [draft.priority for draft in drafts] == [90, 89, 88, 87]
    assert {draft.due_at for draft in drafts} == {GOLDEN_DEADLINE}
    hotline = by_code(drafts)["call_bank_hotline:VCB"]
    assert hotline.title == "Gọi tổng đài Vietcombank"
    assert "6.440.000" in hotline.instructions
    for draft in drafts:
        assert draft.sources
        assert all(source.org and source.title and source.url.startswith("https://") for source in draft.sources)


def test_claimed_receipt_adds_the_balance_check_without_touching_the_loss() -> None:
    drafts = plan(lan_transactions(), claimed_receipt=True)
    assert [draft.rule_code for draft in drafts] == [*CORE_CODES, "check_real_balance"]
    balance = drafts[-1]
    assert balance.priority == 86
    assert balance.due_at == GOLDEN_DEADLINE
    assert balance.sources
    assert "6.440.000" in by_code(drafts)["call_bank_hotline:VCB"].instructions


def test_unconfirmed_transactions_never_reach_the_plan() -> None:
    pending_transfer = transaction(Direction.OUTGOING, 9_000_000, 14, 55, bank="TCB", confirmed=False)
    drafts = plan([*lan_transactions(), pending_transfer])
    assert [draft.rule_code for draft in drafts] == CORE_CODES
    assert {draft.due_at for draft in drafts} == {GOLDEN_DEADLINE}
    instructions = by_code(drafts)["call_bank_hotline:VCB"].instructions
    assert "6.440.000" in instructions
    assert "9.000.000" not in instructions


@pytest.mark.parametrize("name", ["VCB", "vcb", "Vietcombank", " vietcombank "])
def test_bank_code_or_display_name_selects_the_same_hotline(name: str) -> None:
    drafts = plan(lan_transactions(bank=name))
    assert by_code(drafts)["call_bank_hotline:VCB"].title == "Gọi tổng đài Vietcombank"


@pytest.mark.parametrize("name", ["Ngân hàng Lạ", "OTHER", None, "   "])
def test_unknown_bank_falls_back_to_the_generic_hotline(name: str | None) -> None:
    drafts = plan(lan_transactions(bank=name))
    assert [draft.rule_code for draft in drafts] == [
        "stop_transfers",
        "call_bank_hotline:unknown",
        "keep_evidence",
        "report_police",
    ]
    assert by_code(drafts)["call_bank_hotline:unknown"].title == "Gọi tổng đài ngân hàng của bạn"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("VCB", Bank.VCB),
        ("tcb", Bank.TCB),
        ("Techcombank", Bank.TCB),
        ("MOMO", Bank.MOMO),
        ("Viettel Money", Bank.VIETTELMONEY),
        ("Ngân hàng Lạ", Bank.OTHER),
        ("", None),
        (None, None),
    ],
)
def test_agent_bank_maps_codes_and_display_names(name: str | None, expected: Bank | None) -> None:
    assert agent_bank(name) is expected


def test_each_bank_used_for_transfers_gets_its_own_hotline() -> None:
    transfers = [*lan_transactions(), transaction(Direction.OUTGOING, 700_000, 14, 40, bank="Techcombank")]
    drafts = plan(transfers)
    assert [draft.rule_code for draft in drafts][:3] == ["stop_transfers", "call_bank_hotline:VCB", "call_bank_hotline:TCB"]
    assert by_code(drafts)["call_bank_hotline:TCB"].title == "Gọi tổng đài Techcombank"


def test_after_the_golden_window_reporting_moves_to_today_with_a_one_day_deadline() -> None:
    later = PLAN_CLOCK + timedelta(hours=1)
    drafts = by_code(plan(lan_transactions(), now=later))
    for code in ("stop_transfers", "call_bank_hotline:VCB", "keep_evidence"):
        assert drafts[code].priority >= 80
        assert drafts[code].due_at == later + timedelta(minutes=30)
    assert drafts["report_police"].priority == 60
    assert drafts["report_police"].due_at == later + timedelta(hours=24)


def test_plan_without_confirmed_transactions_still_has_the_core_actions() -> None:
    drafts = plan([])
    assert [draft.rule_code for draft in drafts] == [
        "stop_transfers",
        "call_bank_hotline:unknown",
        "keep_evidence",
        "report_police",
    ]
    assert all(draft.sources for draft in drafts)


def test_priorities_follow_the_urgency_groups_and_never_cross_group_floors() -> None:
    items = [
        *(PlanItem(id=f"now_{index}", code="now_item", title="Ngay", priority=1) for index in range(12)),
        PlanItem(id="today_0", code="today_item", title="Hôm nay", priority=2),
        *(PlanItem(id=f"later_{index}", code="later_item", title="Sau", priority=3) for index in range(32)),
    ]
    priorities = [draft.priority for draft in drafts_from_plan(items)]
    assert priorities[:12] == [90, 89, 88, 87, 86, 85, 84, 83, 82, 81, 80, 80]
    assert priorities[12] == 60
    assert priorities[13:] == [*range(30, -1, -1), 0]


def test_amount_beyond_the_library_range_is_a_field_error_not_a_crash() -> None:
    oversized = transaction(Direction.OUTGOING, 200_000_000_000, 14, 48)
    with pytest.raises(AppException) as raised:
        plan([oversized])
    assert raised.value.code is ErrorCode.FIELD_VALUE_INVALID
    assert raised.value.details[0].field == "transaction"
    assert "200000000000" not in str(raised.value.details)


def source(name: str) -> SourceRefValue:
    return SourceRefValue(org=f"{name} org", label=name, title=f"{name} title", url=f"https://example.test/{name}", published="")


def draft(code: str, priority: int, title: str = "Việc") -> ActionDraft:
    return ActionDraft(
        rule_code=code,
        title=title,
        instructions=f"Làm {code}",
        priority=priority,
        due_at=GOLDEN_DEADLINE,
        sources=(source(code),),
    )


def run_sync(world: World, case_id: UUID, drafts: Sequence[ActionDraft]) -> list[ActionItem]:
    async def scenario() -> list[ActionItem]:
        async with world.runtime.transaction() as repos:
            return await sync_action_drafts(world.runtime, repos, case_id, drafts)

    return asyncio.run(scenario())


def test_sync_keeps_completed_items_and_drops_only_obsolete_pending_ones() -> None:
    world = build_world()
    case_id = uuid4()
    first = run_sync(
        world,
        case_id,
        [draft("stop_transfers", 90), draft("keep_evidence", 89), draft("check_real_balance", 88), draft("report_police", 87)],
    )
    created = {item.rule_code: item for item in first}
    assert {item.due_at for item in first} == {GOLDEN_DEADLINE}
    assert created["keep_evidence"].sources == (source("keep_evidence"),)
    state = world.store.state.action_items
    for code in ("keep_evidence", "check_real_balance"):
        item = created[code]
        state[item.id] = replace(item, status=ActionStatus.DONE, completed_at=PLAN_CLOCK)
    second = run_sync(
        world,
        case_id,
        [draft("stop_transfers", 90, title="Tiêu đề mới"), draft("keep_evidence", 89), draft("call_bank_hotline:VCB", 88)],
    )
    after = {item.rule_code: item for item in second}
    assert set(after) == {"stop_transfers", "keep_evidence", "check_real_balance", "call_bank_hotline:VCB"}
    assert after["stop_transfers"].id == created["stop_transfers"].id
    assert after["keep_evidence"].status is ActionStatus.DONE
    assert after["check_real_balance"].status is ActionStatus.DONE
    assert after["call_bank_hotline:VCB"].status is ActionStatus.PENDING
    assert after["call_bank_hotline:VCB"].due_at == GOLDEN_DEADLINE
    assert after["call_bank_hotline:VCB"].sources == (source("call_bank_hotline:VCB"),)


def attach_notes(world: World, notes: tuple[ReaderNote, ...]) -> None:
    evidence = world.store.state.evidence
    for key, item in list(evidence.items()):
        evidence[key] = replace(item, reader_notes=notes)


def reach_confirmable(case: CaseClient) -> None:
    assert case.upload(png_bytes(b"lan")).status_code == 201
    assert case.process().status_code == 200
    for key in ("victim.full_name", "victim.phone", "recipient.account_number"):
        assert case.confirm_field(case.field(key)).status_code == 200
    for item in case.review()["transactions"]:
        assert case.confirm_transaction(item).status_code == 200


def lan_case(*, bank_name: str | None = "VCB", notes: tuple[ReaderNote, ...] = ()) -> CaseClient:
    client, world = build_client(transactions=LAN_TRANSFERS, bank_name=bank_name)
    case = create_case(client, world)
    reach_confirmable(case)
    attach_notes(world, notes)
    world.clock.current = PLAN_CLOCK
    confirmed = case.call("POST", "/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert assert_envelope(confirmed)["data"]["totals"]["loss_vnd"] == 6_440_000
    return case


def action_items(case: CaseClient) -> list[dict[str, Any]]:
    response = case.call("GET", "/action-items")
    assert response.status_code == 200
    return list(assert_envelope(response)["data"]["items"])


def test_action_items_api_returns_sources_deadlines_and_grouped_priorities() -> None:
    case = lan_case()
    items = action_items(case)
    assert [item["rule_code"] for item in items] == CORE_CODES
    assert [item["priority"] for item in items] == [90, 89, 88, 87]
    assert {datetime.fromisoformat(item["due_at"]) for item in items} == {GOLDEN_DEADLINE}
    assert items[1]["title"] == "Gọi tổng đài Vietcombank"
    assert "6.440.000" in items[1]["instructions"]
    for item in items:
        assert item["status"] == "pending" and item["completed_at"] is None
        assert item["sources"]
        for reference in item["sources"]:
            assert set(reference) == SOURCE_KEYS
            assert reference["org"] and reference["title"] and reference["url"].startswith("https://")


def test_confirm_uses_the_claimed_receipt_note_on_evidence() -> None:
    case = lan_case(notes=(CLAIMED_NOTE,))
    items = action_items(case)
    assert [item["rule_code"] for item in items] == [*CORE_CODES, "check_real_balance"]
    assert items[-1]["priority"] == 86 and items[-1]["sources"]


def test_bank_display_name_on_the_transactions_selects_the_bank_hotline() -> None:
    items = action_items(lan_case(bank_name="Vietcombank"))
    assert items[1]["rule_code"] == "call_bank_hotline:VCB"


def test_unknown_bank_name_produces_the_generic_hotline_through_the_api() -> None:
    items = action_items(lan_case(bank_name="Ngan hang khong ro"))
    hotline = next(item for item in items if item["rule_code"].startswith("call_bank_hotline"))
    assert hotline["rule_code"] == "call_bank_hotline:unknown"
    assert hotline["title"] == "Gọi tổng đài ngân hàng của bạn"


def test_reconfirming_keeps_done_actions_and_drops_obsolete_pending_ones() -> None:
    case = lan_case(notes=(CLAIMED_NOTE,))
    before = {item["rule_code"]: item for item in action_items(case)}
    stop = before["stop_transfers"]
    done = case.call(
        "PATCH",
        f"/action-items/{stop['id']}",
        json={"status": "done"},
        headers={"If-Match": f'"{stop["version"]}"'},
    )
    assert done.status_code == 200
    attach_notes(case.world, ())
    edited = case.review()["transactions"][0]
    assert case.confirm_transaction(edited, counterparty_name="NGUYEN VAN C").status_code == 200
    assert assert_envelope(case.process("process-key-0002"))["data"]["status"] == "needs_review"
    assert case.call("POST", "/confirm").status_code == 200
    after = {item["rule_code"]: item for item in action_items(case)}
    assert list(after) == CORE_CODES
    assert after["stop_transfers"]["id"] == stop["id"]
    assert after["stop_transfers"]["status"] == "done"
    assert after["stop_transfers"]["completed_at"] is not None
    assert {code: item["id"] for code, item in after.items()} == {code: before[code]["id"] for code in CORE_CODES}


def stored_case_status(world: World) -> CaseStatus:
    return next(iter(world.store.state.cases.values()))[0].status


def test_out_of_range_amount_fails_confirm_with_a_field_error_and_commits_nothing() -> None:
    client, world = build_client(transactions=(("outgoing", 200_000_000_000, "2026-11-29T14:48:00+07:00", "FT0009"),))
    case = create_case(client, world)
    reach_confirmable(case)
    response = case.call("POST", "/confirm")
    assert response.status_code == 422
    assert error_code(response) == "FIELD_VALUE_INVALID"
    assert assert_envelope(response)["error"]["details"][0]["field"] == "transaction"
    assert world.store.state.action_items == {}
    assert world.store.state.links == []
    assert stored_case_status(world) is CaseStatus.NEEDS_REVIEW


class ExplodingPlanner:
    def default_plan(
        self,
        transactions: Sequence[Transaction],
        *,
        claimed_receipt: bool,
        now: datetime,
    ) -> list[ActionDraft]:
        raise RuntimeError("planner broke on account 970412345678")


def test_unexpected_planner_failure_is_a_generic_500_and_rolls_back(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR)
    world = build_world(vision_output(transactions=LAN_TRANSFERS))
    runtime = replace(world.runtime, planner=ExplodingPlanner())
    case = create_case(TestClient(build_app(runtime), raise_server_exceptions=False), world)
    reach_confirmable(case)
    response = case.call("POST", "/confirm")
    assert response.status_code == 500
    assert error_code(response) == "INTERNAL_SERVER_ERROR"
    assert "970412345678" not in response.text
    assert "970412345678" not in caplog.text
    assert world.store.state.action_items == {}
    assert world.store.state.links == []
    assert stored_case_status(world) is CaseStatus.NEEDS_REVIEW
    assert action_items(case) == []
