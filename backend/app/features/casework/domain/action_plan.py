from dataclasses import dataclass
from datetime import datetime
from typing import Literal

PlannedBy = Literal["ai", "rules"]


@dataclass(frozen=True, slots=True)
class SourceRefValue:
    org: str
    label: str
    title: str
    url: str
    published: str


@dataclass(frozen=True, slots=True)
class ActionDraft:
    rule_code: str
    title: str
    instructions: str
    priority: int
    due_at: datetime | None
    sources: tuple[SourceRefValue, ...]


@dataclass(frozen=True, slots=True)
class NarrativePlan:
    drafts: tuple[ActionDraft, ...]
    activity: tuple[str, ...]
    planned_by: PlannedBy
