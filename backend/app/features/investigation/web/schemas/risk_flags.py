from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.features.investigation.contracts import CreateFlagInput
from app.features.investigation.web.schemas.common import RequestSchema, ResponseSchema

ComponentVersionText = Annotated[str, StringConstraints(min_length=1, max_length=128)]
ReasonCodeText = Annotated[str, StringConstraints(min_length=1, max_length=64)]
NoteText = Annotated[str, StringConstraints(max_length=1000)]
RequiredNoteText = Annotated[str, StringConstraints(min_length=1, max_length=1000)]


class CreateRiskFlagRequest(RequestSchema):
    entity_id: UUID
    risk_level: Literal["low", "medium", "high"]
    reason_codes: Annotated[list[ReasonCodeText], Field(min_length=1, max_length=10)]
    expires_at: datetime | None = None
    component_version: ComponentVersionText

    def to_input(self) -> CreateFlagInput:
        return CreateFlagInput(
            entity_id=self.entity_id,
            risk_level=self.risk_level,
            reason_codes=tuple(self.reason_codes),
            expires_at=self.expires_at,
            component_version=self.component_version,
        )


class ApproveRiskFlagRequest(RequestSchema):
    review_note: NoteText | None = None


class ReasonRequest(RequestSchema):
    reason: RequiredNoteText


class RiskFlagSchema(ResponseSchema):
    flag_id: UUID
    entity_id: UUID
    entity_type: str | None
    masked_value: str | None
    risk_level: str
    reason_codes: list[str]
    supporting_case_count: int
    status: str
    approved_by: str | None
    approved_at: datetime | None
    expires_at: datetime | None
    review_note: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    etag: str


class RiskFlagPageSchema(ResponseSchema):
    items: list[RiskFlagSchema]
    next_cursor: str | None
