from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import StringConstraints, model_validator

from app.features.casework.application.commands import CreateCaseCommand
from app.features.casework.domain.states import ReporterRole
from app.features.casework.web.schemas.common import RequestSchema, ResponseSchema

ShortName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Relationship = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ContactText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ConsentVersion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


class HelperInfoRequest(RequestSchema):
    name: ShortName
    relationship: Relationship
    contact: ContactText | None = None


class ConsentRequest(RequestSchema):
    accepted: bool
    version: ConsentVersion


class CreateCaseRequest(RequestSchema):
    reporter_role: ReporterRole
    helper_info: HelperInfoRequest | None = None
    consent: ConsentRequest

    @model_validator(mode="after")
    def validate_helper(self) -> Self:
        if self.reporter_role is ReporterRole.HELPER and self.helper_info is None:
            raise ValueError("helper_info is required for helpers")
        if self.reporter_role is ReporterRole.VICTIM and self.helper_info is not None:
            raise ValueError("helper_info is only allowed for helpers")
        return self

    def to_command(self) -> CreateCaseCommand:
        return CreateCaseCommand(
            reporter_role=self.reporter_role,
            helper_info=self.helper_info.model_dump(exclude_none=True) if self.helper_info else None,
            consent_accepted=self.consent.accepted,
            consent_version=self.consent.version,
        )


class CaseSummarySchema(ResponseSchema):
    id: UUID
    status: str
    reporter_role: str
    expires_at: datetime
    allowed_actions: list[str]


class CaseCreatedSchema(ResponseSchema):
    case: CaseSummarySchema
    access_token: str


class CaseProgressSchema(ResponseSchema):
    image_count: int
    text_evidence_count: int
    pending_field_count: int
    pending_question_count: int
    document_count: int


class CaseDetailSchema(ResponseSchema):
    id: UUID
    status: str
    reporter_role: str
    incident_summary: str | None
    incident_at: datetime | None
    urgent_score: int
    progress: CaseProgressSchema
    expires_at: datetime
    allowed_actions: list[str]
