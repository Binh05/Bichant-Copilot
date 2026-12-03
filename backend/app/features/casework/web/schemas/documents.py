from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field

from app.features.casework.domain.states import DocumentType
from app.features.casework.web.schemas.common import RequestSchema, ResponseSchema


class CreateDocumentsRequest(RequestSchema):
    document_types: Annotated[list[DocumentType], Field(min_length=1, max_length=3)]


class DocumentSchema(ResponseSchema):
    id: UUID
    document_type: str
    bank_name: str | None
    created_at: datetime
    is_stale: bool


class DocumentListSchema(ResponseSchema):
    items: list[DocumentSchema]


class DocumentAccessSchema(ResponseSchema):
    url: str
    expires_at: datetime
    expires_in_seconds: int
    content_type: str
    disclaimer: str
