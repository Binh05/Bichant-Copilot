from datetime import datetime
from typing import Literal
from uuid import UUID

from app.features.investigation.web.schemas.common import ResponseSchema


class TotalsSchema(ResponseSchema):
    total_outgoing_vnd: int
    total_incoming_vnd: int
    loss_vnd: int
    currency: Literal["VND"] = "VND"


class TransactionSchema(ResponseSchema):
    transaction_id: UUID
    direction: str
    amount_vnd: int
    occurred_at: datetime
    counterparty_entity_id: UUID | None


class CaseEntitySchema(ResponseSchema):
    entity_id: UUID
    entity_type: str
    masked_value: str
    roles: list[str]


class ActionProgressSchema(ResponseSchema):
    total: int
    pending: int
    done: int
    skipped: int


class CaseDetailSchema(ResponseSchema):
    case_id: UUID
    status: str
    urgent_score: int
    score_version: str
    incident_at: datetime | None
    created_at: datetime
    totals: TotalsSchema
    timeline: list[TransactionSchema]
    entities: list[CaseEntitySchema]
    action_progress: ActionProgressSchema
