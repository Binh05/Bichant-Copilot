from collections.abc import Sequence

from app.features.investigation.application.cursors import (
    decode_queue_cursor,
    encode_queue_cursor,
)
from app.features.investigation.application.errors import invalid_field
from app.features.investigation.application.mapping import to_queue_item
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.application.scanning import (
    scan_confirmed_cases,
    scan_pending_flag_entities,
)
from app.features.investigation.contracts import QueuePageDto
from app.features.investigation.domain.queue_order import (
    InvalidQueueFilter,
    clamp_score,
    filter_fingerprint,
    parse_min_score,
    parse_statuses,
    sort_key,
)


async def list_queue(
    runtime: Runtime,
    statuses: Sequence[str] | None,
    min_urgent_score: int | None,
    cursor: str | None,
    limit: int,
) -> QueuePageDto:
    try:
        selected = parse_statuses(statuses)
        minimum = parse_min_score(min_urgent_score)
    except InvalidQueueFilter as invalid:
        raise invalid_field(invalid.field) from invalid
    if isinstance(limit, bool) or not 1 <= limit <= 100:
        raise invalid_field("limit")
    fingerprint = filter_fingerprint(selected, minimum)
    after = decode_queue_cursor(fingerprint, cursor)
    cases = await scan_confirmed_cases(runtime)
    ranked = sorted(
        (
            (sort_key(case.urgent_score, case.incident_at, case.created_at, case.case_id), case)
            for case in cases
            if case.status in selected and clamp_score(case.urgent_score) >= minimum
        ),
        key=lambda pair: pair[0],
    )
    remaining = [pair for pair in ranked if after is None or pair[0] > after]
    page = remaining[:limit]
    next_cursor = encode_queue_cursor(fingerprint, page[-1][0]) if len(remaining) > limit else None
    pending = await scan_pending_flag_entities(runtime) if page else frozenset()
    return QueuePageDto(
        items=tuple(to_queue_item(case, pending) for _, case in page),
        next_cursor=next_cursor,
    )
