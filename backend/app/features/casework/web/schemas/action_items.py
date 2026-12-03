from datetime import datetime
from typing import Literal
from uuid import UUID

from app.features.casework.domain.states import ActionStatus
from app.features.casework.web.schemas.common import (
    RequestSchema,
    ResponseSchema,
    SourceRefSchema,
)


class ActionItemPatchRequest(RequestSchema):
    status: Literal["done", "skipped"]

    def to_status(self) -> ActionStatus:
        return ActionStatus(self.status)


class ActionItemSchema(ResponseSchema):
    id: UUID
    rule_code: str
    title: str
    instructions: str
    priority: int
    due_at: datetime | None
    status: str
    completed_at: datetime | None
    version: int
    sources: list[SourceRefSchema]


class ActionItemListSchema(ResponseSchema):
    items: list[ActionItemSchema]
