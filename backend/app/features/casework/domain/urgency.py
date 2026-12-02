from dataclasses import dataclass
from datetime import datetime, timedelta

URGENT_SCORE_VERSION = "hackathon-v1"
MIN_SCORE = 0
MAX_SCORE = 100

_RECENCY_POINTS = (
    (timedelta(minutes=30), 40),
    (timedelta(hours=2), 30),
    (timedelta(hours=24), 20),
    (timedelta(hours=72), 10),
)
_LOSS_POINTS = (
    (100_000_000, 30),
    (20_000_000, 25),
    (5_000_000, 20),
    (1, 10),
)
_OUTGOING_POINTS = (
    (3, 15),
    (2, 10),
    (1, 5),
)
RECIPIENT_POINTS = 10
CONTACT_POINTS = 5


@dataclass(frozen=True, slots=True)
class UrgencyInputs:
    scored_at: datetime
    incident_at: datetime | None
    loss_vnd: int
    outgoing_count: int
    has_recipient_entity: bool
    has_contact_entity: bool


def recency_points(scored_at: datetime, incident_at: datetime | None) -> int:
    if incident_at is None:
        return 0
    elapsed = scored_at - incident_at
    return next((points for limit, points in _RECENCY_POINTS if elapsed <= limit), 0)


def loss_points(loss_vnd: int) -> int:
    return next((points for floor, points in _LOSS_POINTS if loss_vnd >= floor), 0)


def outgoing_points(outgoing_count: int) -> int:
    return next((points for floor, points in _OUTGOING_POINTS if outgoing_count >= floor), 0)


def urgent_score(inputs: UrgencyInputs) -> int:
    total = (
        recency_points(inputs.scored_at, inputs.incident_at)
        + loss_points(inputs.loss_vnd)
        + outgoing_points(inputs.outgoing_count)
        + (RECIPIENT_POINTS if inputs.has_recipient_entity else 0)
        + (CONTACT_POINTS if inputs.has_contact_entity else 0)
    )
    return min(max(total, MIN_SCORE), MAX_SCORE)
