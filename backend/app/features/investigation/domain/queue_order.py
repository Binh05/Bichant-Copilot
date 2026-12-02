from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

MIN_SCORE = 0
MAX_SCORE = 100
MAX_STATUS_TOKENS = 20
CASE_STATUSES = (
    "created",
    "processing",
    "needs_followup",
    "needs_review",
    "confirmed",
    "ready",
    "closed",
)
DEFAULT_STATUSES = tuple(status for status in CASE_STATUSES if status != "closed")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)

SortKey = tuple[int, int, int, int, str]


class InvalidQueueFilter(ValueError):
    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


def clamp_score(value: int) -> int:
    return min(max(value, MIN_SCORE), MAX_SCORE)


def parse_statuses(values: Sequence[str] | None) -> tuple[str, ...]:
    if not values:
        return DEFAULT_STATUSES
    tokens = [token.strip() for value in values for token in value.split(",")]
    if len(tokens) > MAX_STATUS_TOKENS or any(token not in CASE_STATUSES for token in tokens):
        raise InvalidQueueFilter("status")
    return tuple(status for status in CASE_STATUSES if status in tokens)


def parse_min_score(value: int | None) -> int:
    if value is None:
        return MIN_SCORE
    if isinstance(value, bool) or not MIN_SCORE <= value <= MAX_SCORE:
        raise InvalidQueueFilter("min_urgent_score")
    return value


def filter_fingerprint(statuses: Sequence[str], min_score: int) -> str:
    return f"{','.join(statuses)}|{min_score}"


def _micros(moment: datetime) -> int:
    return (moment.astimezone(UTC) - _EPOCH) // _MICROSECOND


def sort_key(
    urgent_score: int,
    incident_at: datetime | None,
    created_at: datetime,
    case_id: UUID,
) -> SortKey:
    return (
        -clamp_score(urgent_score),
        1 if incident_at is None else 0,
        0 if incident_at is None else _micros(incident_at),
        _micros(created_at),
        str(case_id),
    )
