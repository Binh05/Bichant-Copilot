from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import StringConstraints

from app.features.risk_registry.contracts import SubmitAppealCommand
from app.features.risk_registry.web.schemas.common import RequestSchema, ResponseSchema

AppealReferenceText = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
RawEmail = Annotated[str, StringConstraints(min_length=1, max_length=320)]
RawStatement = Annotated[str, StringConstraints(min_length=1, max_length=20000)]


class AppealRequest(RequestSchema):
    appeal_reference: AppealReferenceText
    contact_email: RawEmail
    statement: RawStatement

    def to_command(self) -> SubmitAppealCommand:
        return SubmitAppealCommand(
            appeal_reference=self.appeal_reference,
            contact_email=self.contact_email,
            statement=self.statement,
        )


class AppealReceiptSchema(ResponseSchema):
    appeal_id: UUID
    receipt: str
    status: Literal["open"]
    created_at: datetime
