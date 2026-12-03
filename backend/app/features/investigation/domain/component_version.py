import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

VERSION_PREFIX = "sha256:"


@dataclass(frozen=True, slots=True)
class CaseNode:
    case_id: UUID
    loss_vnd: int
    incident_at: datetime | None


@dataclass(frozen=True, slots=True)
class EntityNode:
    entity_id: UUID
    entity_type: str
    masked_value: str
    supporting_case_count: int
    recipient_case_count: int
    roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EdgeNode:
    case_id: UUID
    entity_id: UUID
    role: str


def canonical_order(
    cases: Sequence[CaseNode],
    entities: Sequence[EntityNode],
    edges: Sequence[EdgeNode],
) -> tuple[
    tuple[CaseNode, ...],
    tuple[EntityNode, ...],
    tuple[EdgeNode, ...],
]:
    return (
        tuple(sorted(cases, key=lambda item: str(item.case_id))),
        tuple(
            EntityNode(
                entity_id=item.entity_id,
                entity_type=item.entity_type,
                masked_value=item.masked_value,
                supporting_case_count=item.supporting_case_count,
                recipient_case_count=item.recipient_case_count,
                roles=tuple(sorted(set(item.roles))),
            )
            for item in sorted(entities, key=lambda item: str(item.entity_id))
        ),
        tuple(sorted(edges, key=lambda item: (str(item.case_id), str(item.entity_id), item.role))),
    )


def compute_version(
    cases: Sequence[CaseNode],
    entities: Sequence[EntityNode],
    edges: Sequence[EdgeNode],
) -> str:
    ordered_cases, ordered_entities, ordered_edges = canonical_order(cases, entities, edges)
    payload = {
        "cases": [
            [
                str(item.case_id),
                item.loss_vnd,
                None if item.incident_at is None else item.incident_at.astimezone(UTC).isoformat(),
            ]
            for item in ordered_cases
        ],
        "entities": [
            [
                str(item.entity_id),
                item.entity_type,
                item.masked_value,
                item.supporting_case_count,
                item.recipient_case_count,
                list(item.roles),
            ]
            for item in ordered_entities
        ],
        "edges": [[str(item.case_id), str(item.entity_id), item.role] for item in ordered_edges],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return VERSION_PREFIX + hashlib.sha256(canonical.encode("ascii")).hexdigest()
