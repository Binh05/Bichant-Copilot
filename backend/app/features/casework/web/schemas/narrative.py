from typing import Annotated, Literal

from pydantic import StringConstraints

from app.features.casework.web.schemas.action_items import ActionItemSchema
from app.features.casework.web.schemas.common import RequestSchema, ResponseSchema

MAX_NARRATIVE_LENGTH = 5000

NarrativeContent = Annotated[str, StringConstraints(min_length=1, max_length=MAX_NARRATIVE_LENGTH)]


class NarrativeRequest(RequestSchema):
    content: NarrativeContent


class NarrativeSchema(ResponseSchema):
    items: list[ActionItemSchema]
    activity: list[str]
    planned_by: Literal["ai", "rules"] | None
