from datetime import datetime
from uuid import UUID

from app.features.investigation.web.schemas.common import ResponseSchema


class QueueItemSchema(ResponseSchema):
    case_id: UUID
    status: str
    urgent_score: int
    incident_at: datetime | None
    loss_vnd: int
    entity_count: int
    masked_entities: list[str]
    pending_risk_review: bool


class QueuePageSchema(ResponseSchema):
    items: list[QueueItemSchema]
    next_cursor: str | None
