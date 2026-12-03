import logging
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from giovang_agent.llm import (
    Budget,
    ConverseRequest,
    ConverseResponse,
    FakeClient,
    tool_reply,
)
from giovang_agent.narrative import TOOL_NAME as NARRATIVE_TOOL

from app.features.casework.domain.states import CaseStatus, FieldStatus
from app.features.casework.infrastructure.agent_plan import (
    TIMEOUT_ACTIVITY,
    LibraryActionPlanner,
)
from app.features.casework.tests.fakes import World, build_world
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    vision_output,
)

STORY = "Tôi bị rủ làm nhiệm vụ trên Telegram, đã cài ứng dụng họ gửi và vẫn đang nhắn với họ."
CORE_CODES = {"stop_transfers", "call_bank_hotline:VCB", "keep_evidence", "report_police"}
NARRATIVE_FACTS = {
    "scam_type": "task",
    "channel": "telegram",
    "shared_otp_or_password": "no",
    "shared_card_details": "no",
    "installed_unknown_app": "yes",
    "still_in_contact": "yes",
    "confidence": "high",
}


def budget(tmp_path: Path) -> Budget:
    return Budget(daily_usd=1.0, max_calls_per_case=40, log_path=tmp_path / "usage.jsonl")


def ai_turn() -> FakeClient:
    return FakeClient(
        tool_reply(NARRATIVE_TOOL, NARRATIVE_FACTS),
        tool_reply("update_plan", {"items": [{"card": "K-62"}, {"card": "K-32"}]}),
        tool_reply("finish", {}),
    )


def world_with(planner: Any) -> World:
    world = build_world(vision_output())
    world.runtime = replace(world.runtime, planner=planner)
    return world


def ready_case_with(planner: Any) -> CaseClient:
    world = world_with(planner)
    client, _ = build_client(world)
    case = create_case(client, world)
    case.reach_ready()
    return case


def tell(case: CaseClient, content: Any = STORY) -> Any:
    return case.call("PUT", "/narrative", json={"content": content})


def rule_codes(data: dict[str, Any]) -> set[str]:
    return {item["rule_code"] for item in data["items"]}


def confirmed_stories(case: CaseClient) -> list[str]:
    return [
        item.confirmed_value
        for item in case.world.store.state.fields.values()
        if item.field_key == "incident.summary" and item.status is FieldStatus.CONFIRMED
    ]


def test_ready_case_story_lets_the_agent_add_sourced_items(tmp_path: Path) -> None:
    fake = ai_turn()
    usage = budget(tmp_path)
    case = ready_case_with(LibraryActionPlanner(client_factory=lambda: fake, budget_factory=lambda: usage))
    response = tell(case)
    data = assert_envelope(response)["data"]
    assert response.status_code == 200
    assert data["planned_by"] == "ai"
    assert CORE_CODES | {"remove_unknown_app", "stop_replying"} <= rule_codes(data)
    assert all(item["sources"] for item in data["items"])
    assert data["activity"] and all(isinstance(line, str) for line in data["activity"])
    assert fake.calls == 3
    assert STORY not in fake.requests[1].to_api()["messages"][0]["content"][0]["text"]
    listed = assert_envelope(case.call("GET", "/action-items"))["data"]["items"]
    assert {item["rule_code"] for item in listed} == rule_codes(data)
    assert confirmed_stories(case) == [STORY]
    stored, _ = case.world.store.state.cases[UUID(case.case_id)]
    assert stored.status is CaseStatus.READY and stored.incident_summary == STORY


def test_without_a_model_the_default_plan_is_kept_and_marked_rules(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    case = ready_case_with(LibraryActionPlanner())
    data = assert_envelope(tell(case))["data"]
    assert data["planned_by"] == "rules"
    assert rule_codes(data) == CORE_CODES
    assert data["activity"]
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert "Narrative planning used the default plan because the model did not answer" in warnings
    assert STORY not in caplog.text


def test_done_items_stay_done_when_the_plan_is_rebuilt(tmp_path: Path) -> None:
    usage = budget(tmp_path)
    case = ready_case_with(LibraryActionPlanner(client_factory=ai_turn, budget_factory=lambda: usage))
    items = assert_envelope(case.call("GET", "/action-items"))["data"]["items"]
    first = next(item for item in items if item["rule_code"] == "stop_transfers")
    patched = case.call(
        "PATCH",
        f"/action-items/{first['id']}",
        json={"status": "done"},
        headers={"If-Match": f'"{first["version"]}"'},
    )
    assert patched.status_code == 200
    data = assert_envelope(tell(case))["data"]
    done = next(item for item in data["items"] if item["rule_code"] == "stop_transfers")
    assert done["status"] == "done" and done["id"] == first["id"]


def test_case_under_review_only_stores_the_confirmed_story() -> None:
    planner = LibraryActionPlanner(client_factory=lambda: pytest.fail("model must not be called"))
    world = world_with(planner)
    client, _ = build_client(world)
    case = create_case(client, world)
    assert case.upload(png_bytes(b"review")).status_code == 201
    assert assert_envelope(case.process())["data"]["status"] == "needs_review"
    response = tell(case, "Lần đầu kể")
    assert assert_envelope(response)["data"] == {"items": [], "activity": [], "planned_by": None}
    tell(case, "Kể lại cho rõ")
    assert confirmed_stories(case) == ["Kể lại cho rõ"]


def test_closed_case_rejects_the_story() -> None:
    case = ready_case_with(LibraryActionPlanner())
    stored, token_hash = case.world.store.state.cases[UUID(case.case_id)]
    case.world.store.state.cases[stored.id] = (replace(stored, status=CaseStatus.CLOSED), token_hash)
    response = tell(case)
    assert response.status_code == 409 and error_code(response) == "INVALID_CASE_STATE"


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"content": ""}, "VALIDATION_ERROR"),
        ({"content": "a" * 5001}, "VALIDATION_ERROR"),
        ({"content": STORY, "extra": True}, "VALIDATION_ERROR"),
        ({"content": "   "}, "FIELD_VALUE_INVALID"),
    ],
)
def test_invalid_story_is_rejected_before_anything_is_stored(payload: dict[str, Any], code: str) -> None:
    case = ready_case_with(LibraryActionPlanner())
    before = dict(case.world.store.state.fields)
    response = case.call("PUT", "/narrative", json=payload)
    assert response.status_code == 422 and error_code(response) == code
    assert case.world.store.state.fields == before


def test_wrong_token_cannot_tell_a_story_for_another_case() -> None:
    case = ready_case_with(LibraryActionPlanner())
    response = case.client.put(
        case.path("/narrative"),
        json={"content": STORY},
        headers={"Authorization": "Bearer gv_case_" + "x" * 43},
    )
    assert response.status_code == 404 and error_code(response) == "CASE_NOT_FOUND"
    assert confirmed_stories(case) == []


class RecordingPlanner(LibraryActionPlanner):
    def __init__(self, world_ref: dict[str, World], **options: Any) -> None:
        super().__init__(**options)
        self.world_ref = world_ref
        self.open_transactions: list[int] = []
        self.during: Any = None

    async def narrative_plan(self, *args: Any, **kwargs: Any) -> Any:
        world = self.world_ref["world"]
        self.open_transactions.append(world.store.open_transactions)
        if self.during is not None:
            self.during(world)
        return await super().narrative_plan(*args, **kwargs)


def recording_case() -> tuple[CaseClient, RecordingPlanner]:
    holder: dict[str, World] = {}
    planner = RecordingPlanner(holder)
    world = world_with(planner)
    holder["world"] = world
    client, _ = build_client(world)
    case = create_case(client, world)
    case.reach_ready()
    return case, planner


def test_model_planning_runs_outside_every_database_transaction() -> None:
    case, planner = recording_case()
    assert tell(case).status_code == 200
    assert planner.open_transactions == [0]


def test_plan_is_discarded_when_transactions_change_during_planning() -> None:
    case, planner = recording_case()
    before = {item.rule_code: item.status for item in case.world.store.state.action_items.values()}

    def edit_transaction(world: World) -> None:
        key, stored = next(iter(world.store.state.transactions.items()))
        world.store.state.transactions[key] = replace(stored, version=stored.version + 1)

    planner.during = edit_transaction
    response = tell(case)
    assert response.status_code == 409 and error_code(response) == "STALE_RESOURCE"
    assert {item.rule_code: item.status for item in case.world.store.state.action_items.values()} == before


def test_slow_model_falls_back_to_the_default_plan(tmp_path: Path) -> None:
    release = threading.Event()

    def stall(request: ConverseRequest) -> ConverseResponse:
        release.wait(5)
        return tool_reply(NARRATIVE_TOOL, NARRATIVE_FACTS)

    usage = budget(tmp_path)
    planner = LibraryActionPlanner(
        client_factory=lambda: FakeClient(stall, stall, stall),
        budget_factory=lambda: usage,
        timeout_seconds=lambda: 0.05,
    )
    case = ready_case_with(planner)
    try:
        data = assert_envelope(tell(case))["data"]
    finally:
        release.set()
    assert data["planned_by"] == "rules"
    assert data["activity"] == [TIMEOUT_ACTIVITY]
    assert rule_codes(data) == CORE_CODES


def test_unexpected_planner_error_uses_the_global_error_pipeline() -> None:
    class Exploding(LibraryActionPlanner):
        async def narrative_plan(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError(STORY)

    case = ready_case_with(Exploding())
    response = tell(case)
    body = assert_envelope(response)
    assert response.status_code == 500 and body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert STORY not in response.text
