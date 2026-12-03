from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

from app.features.casework.domain.states import CaseStatus, EntityRole, LinkSource

FINGERPRINT_BYTES: Final = 32
ENTITY_QUERY_CHUNK: Final = 500
SUPPORTING_CASE_STATUSES: Final = (CaseStatus.CONFIRMED, CaseStatus.READY, CaseStatus.CLOSED)
SUPPORTING_ROLES: Final = (EntityRole.RECIPIENT, EntityRole.SENDER, EntityRole.CONTACT)
SUPPORTING_SOURCES: Final = (LinkSource.TRANSACTION, LinkSource.CONFIRMED_FIELD)


@dataclass(frozen=True, slots=True)
class SupportCriteria:
    case_statuses: tuple[CaseStatus, ...]
    roles: tuple[EntityRole, ...]
    sources: tuple[LinkSource, ...]
    now: datetime


@dataclass(frozen=True, slots=True)
class SupportLink:
    case_id: UUID
    entity_id: UUID
    role: EntityRole


@dataclass(frozen=True, slots=True)
class EntitySupport:
    entity_id: UUID
    roles: tuple[str, ...]
    supporting_case_count: int
    recipient_case_count: int


def support_criteria(now: datetime) -> SupportCriteria:
    return SupportCriteria(
        case_statuses=SUPPORTING_CASE_STATUSES,
        roles=SUPPORTING_ROLES,
        sources=SUPPORTING_SOURCES,
        now=now,
    )


def summarize_support(links: Iterable[SupportLink]) -> dict[UUID, EntitySupport]:
    cases: dict[UUID, set[UUID]] = defaultdict(set)
    recipient_cases: dict[UUID, set[UUID]] = defaultdict(set)
    roles: dict[UUID, set[str]] = defaultdict(set)
    for link in links:
        cases[link.entity_id].add(link.case_id)
        roles[link.entity_id].add(link.role.value)
        if link.role is EntityRole.RECIPIENT:
            recipient_cases[link.entity_id].add(link.case_id)
    return {
        entity_id: EntitySupport(
            entity_id=entity_id,
            roles=tuple(sorted(roles[entity_id])),
            supporting_case_count=len(case_ids),
            recipient_case_count=len(recipient_cases[entity_id]),
        )
        for entity_id, case_ids in cases.items()
    }
