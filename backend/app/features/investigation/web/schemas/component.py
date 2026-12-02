from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import StringConstraints

from app.features.investigation.web.schemas.common import RequestSchema, ResponseSchema

ComponentVersionText = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class ComponentCaseSchema(ResponseSchema):
    case_id: UUID
    loss_vnd: int
    incident_at: datetime | None


class ComponentEntitySchema(ResponseSchema):
    entity_id: UUID
    entity_type: str
    masked_value: str
    supporting_case_count: int
    roles: list[str]


class ComponentEdgeSchema(ResponseSchema):
    case_id: UUID
    entity_id: UUID
    role: str


class ComponentSchema(ResponseSchema):
    anchor_case_id: UUID
    computed_at: datetime
    component_version: str
    case_count: int
    entity_count: int
    cases: list[ComponentCaseSchema]
    entities: list[ComponentEntitySchema]
    edges: list[ComponentEdgeSchema]


class BriefRequest(RequestSchema):
    component_version: ComponentVersionText


class BriefFactsSchema(ResponseSchema):
    case_count: int
    total_confirmed_loss_vnd: int
    common_entity_count: int


class BriefSchema(ResponseSchema):
    component_version: str
    facts: BriefFactsSchema
    summary: str
    coordination_draft: str
    requires_staff_review: bool
