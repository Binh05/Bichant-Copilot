from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import StringConstraints

from app.features.investigation.web.schemas.common import RequestSchema, ResponseSchema
from app.features.investigation.web.schemas.risk_flags import RiskFlagSchema

ResolutionNoteText = Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class AppealDecisionRequest(RequestSchema):
    resolution_note: ResolutionNoteText


class AppealSchema(ResponseSchema):
    appeal_id: UUID
    risk_flag_id: UUID
    receipt: str
    contact_email: str
    statement: str
    status: str
    resolution_note: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    etag: str


class AppealPageSchema(ResponseSchema):
    items: list[AppealSchema]
    next_cursor: str | None


class AppealResolutionSchema(ResponseSchema):
    appeal: AppealSchema
    flag: RiskFlagSchema | None
