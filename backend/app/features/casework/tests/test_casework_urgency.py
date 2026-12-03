import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.features.casework.application.confirmed_reads import read_confirmed_case
from app.features.casework.domain.records import Case
from app.features.casework.domain.states import CaseStatus, ReporterRole
from app.features.casework.domain.urgency import (
    URGENT_SCORE_VERSION,
    UrgencyInputs,
    loss_points,
    outgoing_points,
    recency_points,
    urgent_score,
)
from app.features.casework.infrastructure.repositories.cases import SqlCaseRepository
from app.features.casework.tests import fakes
from app.features.casework.tests.fakes import START, build_world
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
    vision_output,
)

INCIDENT = datetime(2026, 11, 29, 7, 5, tzinfo=UTC)
LAN_CONFIRM_DELAY = timedelta(minutes=30)
REQUIRED_KEYS = ("victim.full_name", "victim.phone", "recipient.account_number")


def inputs(**overrides: Any) -> UrgencyInputs:
    values: dict[str, Any] = {
        "scored_at": INCIDENT,
        "incident_at": None,
        "loss_vnd": 0,
        "outgoing_count": 0,
        "has_recipient_entity": False,
        "has_contact_entity": False,
    }
    return UrgencyInputs(**{**values, **overrides})


def test_version_is_hackathon_v1() -> None:
    assert URGENT_SCORE_VERSION == "hackathon-v1"


@pytest.mark.parametrize(
    ("elapsed", "points"),
    [
        (timedelta(0), 40),
        (timedelta(minutes=30), 40),
        (timedelta(minutes=30, seconds=1), 30),
        (timedelta(hours=2), 30),
        (timedelta(hours=2, seconds=1), 20),
        (timedelta(hours=24), 20),
        (timedelta(hours=24, seconds=1), 10),
        (timedelta(hours=72), 10),
        (timedelta(hours=72, seconds=1), 0),
    ],
)
def test_recency_bands(elapsed: timedelta, points: int) -> None:
    assert recency_points(INCIDENT + elapsed, INCIDENT) == points


def test_missing_incident_time_scores_no_recency() -> None:
    assert recency_points(INCIDENT, None) == 0


@pytest.mark.parametrize(
    ("loss", "points"),
    [
        (0, 0),
        (1, 10),
        (4_999_999, 10),
        (5_000_000, 20),
        (19_999_999, 20),
        (20_000_000, 25),
        (99_999_999, 25),
        (100_000_000, 30),
        (5_000_000_000, 30),
    ],
)
def test_loss_bands(loss: int, points: int) -> None:
    assert loss_points(loss) == points


@pytest.mark.parametrize(("count", "points"), [(0, 0), (1, 5), (2, 10), (3, 15), (9, 15)])
def test_outgoing_bands(count: int, points: int) -> None:
    assert outgoing_points(count) == points


def test_entity_bonuses_and_bounds() -> None:
    assert urgent_score(inputs()) == 0
    assert urgent_score(inputs(has_recipient_entity=True)) == 10
    assert urgent_score(inputs(has_contact_entity=True)) == 5
    maximum = inputs(
        incident_at=INCIDENT,
        loss_vnd=10**12,
        outgoing_count=50,
        has_recipient_entity=True,
        has_contact_entity=True,
    )
    assert urgent_score(maximum) == 100


def test_lan_vector_scores_85_by_code() -> None:
    lan = inputs(
        scored_at=INCIDENT + LAN_CONFIRM_DELAY,
        incident_at=INCIDENT,
        loss_vnd=6_440_000,
        outgoing_count=3,
        has_recipient_entity=True,
    )
    assert urgent_score(lan) == 85


def processed_case(**vision: Any) -> CaseClient:
    client, world = build_client(**vision)
    case = create_case(client, world)
    assert case.upload(png_bytes(b"urgency")).status_code == 201
    assert case.process().status_code == 200
    for key in REQUIRED_KEYS:
        assert case.confirm_field(case.field(key)).status_code == 200
    return case


def stored_case(case: CaseClient) -> Case:
    return case.world.store.state.cases[UUID(case.case_id)][0]


def confirm_at(case: CaseClient, delay: timedelta) -> dict[str, Any]:
    case.world.clock.current = INCIDENT + delay
    response = case.call("POST", "/confirm")
    assert response.status_code == 200, response.text
    return dict(assert_envelope(response)["data"])


def test_lan_case_score_is_persisted_and_visible_everywhere() -> None:
    case = processed_case()
    assert stored_case(case).urgent_score == 0
    for transaction in case.review()["transactions"]:
        assert case.confirm_transaction(transaction).status_code == 200
    data = confirm_at(case, LAN_CONFIRM_DELAY)
    assert data["totals"]["loss_vnd"] == 6_440_000
    assert data["case"]["urgent_score"] == 85
    assert stored_case(case).urgent_score == 85
    assert stored_case(case).incident_at == INCIDENT
    read = assert_envelope(case.call("GET"))["data"]
    assert read["urgent_score"] == 85
    dto = asyncio.run(read_confirmed_case(case.world.runtime, UUID(case.case_id)))
    assert dto is not None
    assert dto.urgent_score == 85 and dto.score_version == "hackathon-v1"


def test_only_confirmed_transactions_count_towards_the_score() -> None:
    case = processed_case()
    first = next(item for item in case.review()["transactions"] if item["amount_vnd"] == 200_000)
    assert case.confirm_transaction(first).status_code == 200
    data = confirm_at(case, LAN_CONFIRM_DELAY)
    assert data["totals"]["loss_vnd"] == 200_000
    assert data["case"]["urgent_score"] == 40 + 10 + 5 + 10
    assert stored_case(case).urgent_score == 65


def test_unconfirmed_transactions_give_no_recency_loss_or_outgoing_points() -> None:
    case = processed_case()
    assert all(not item["is_confirmed"] for item in case.review()["transactions"])
    data = confirm_at(case, LAN_CONFIRM_DELAY)
    assert data["totals"]["loss_vnd"] == 0
    assert data["case"]["urgent_score"] == 10
    assert stored_case(case).incident_at is None


def contact_output() -> Any:
    base = vision_output()
    phone = next(item for item in base.fields if item.field_key == "victim.phone")
    contact = phone.model_copy(update={"field_key": "contact.phone", "value": "0987 654 321"})
    return base.model_copy(update={"fields": [*base.fields, contact]})


def test_confirmed_contact_adds_five_points() -> None:
    world = build_world(contact_output())
    client, _ = build_client(world)
    case = create_case(client, world)
    case.upload(png_bytes(b"contact"))
    case.process()
    for key in (*REQUIRED_KEYS, "contact.phone"):
        assert case.confirm_field(case.field(key)).status_code == 200
    for transaction in case.review()["transactions"]:
        assert case.confirm_transaction(transaction).status_code == 200
    data = confirm_at(case, timedelta(hours=3))
    assert data["case"]["urgent_score"] == 20 + 20 + 15 + 10 + 5


def test_blocked_confirmation_keeps_the_previous_score() -> None:
    client, world = build_client()
    case = create_case(client, world)
    case.upload(png_bytes(b"blocked"))
    case.process()
    response = case.call("POST", "/confirm")
    assert response.status_code == 422
    assert error_code(response) == "CASE_NOT_CONFIRMABLE"
    assert stored_case(case).urgent_score == 0


def test_unexpected_save_failure_rolls_back_the_score(monkeypatch: pytest.MonkeyPatch) -> None:
    case = processed_case()
    for transaction in case.review()["transactions"]:
        case.confirm_transaction(transaction)
    async def broken_save(self: Any, case_record: Case) -> None:
        raise RuntimeError("database exploded")
    monkeypatch.setattr(fakes.MemoryCases, "save", broken_save)
    case.world.clock.current = INCIDENT + LAN_CONFIRM_DELAY
    response = case.call("POST", "/confirm")
    assert response.status_code == 500
    assert error_code(response) == "INTERNAL_SERVER_ERROR"
    assert "database exploded" not in response.text
    assert stored_case(case).urgent_score == 0
    assert stored_case(case).status is CaseStatus.NEEDS_REVIEW


class CapturingSession:
    def __init__(self) -> None:
        self.compiled: list[Any] = []

    async def execute(self, statement: Any, parameters: Any = None) -> None:
        self.compiled.append(statement.compile(dialect=postgresql.dialect()))


def test_sql_repository_save_persists_the_urgent_score() -> None:
    case = Case(
        id=uuid4(),
        status=CaseStatus.READY,
        reporter_role=ReporterRole.VICTIM,
        helper_info=None,
        incident_summary=None,
        incident_at=INCIDENT,
        urgent_score=85,
        consent_version="v1",
        consented_at=START,
        created_at=START,
        updated_at=START,
        expires_at=START + timedelta(hours=24),
    )
    session = CapturingSession()
    asyncio.run(SqlCaseRepository(session).save(case))  # type: ignore[arg-type]
    [update] = session.compiled
    assert str(update).startswith("UPDATE cases SET")
    assert "urgent_score=%(urgent_score)s" in str(update)
    assert update.params["urgent_score"] == 85
    assert update.params["status"] == "ready"
