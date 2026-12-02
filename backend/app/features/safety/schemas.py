from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.features.safety.rules import ChecklistScenario, RiskLevel, ScamPattern

MAX_MESSAGE_LENGTH = 10_000

MessageContent = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_LENGTH),
]
ContextCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,49}$")]


class ChecklistItem(BaseModel):
    code: str
    priority: int
    title: str
    instructions: str


class ChecklistData(BaseModel):
    items: list[ChecklistItem]


class ScamCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: MessageContent
    context: ContextCode | None = None


class ScamCheckResult(BaseModel):
    risk_level: RiskLevel
    matched_patterns: list[ScamPattern]
    reasons: list[str]
    recommended_actions: list[str]
    wrong_transfer_guidance: str | None
    disclaimer: str


__all__ = [
    "ChecklistData",
    "ChecklistItem",
    "ChecklistScenario",
    "ScamCheckRequest",
    "ScamCheckResult",
]
