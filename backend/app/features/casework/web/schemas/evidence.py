from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import StringConstraints

from app.features.casework.web.schemas.common import RequestSchema, ResponseSchema

TextContent = Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]


class TextEvidenceRequest(RequestSchema):
    content: TextContent


class EvidenceSchema(ResponseSchema):
    id: UUID
    evidence_type: str
    original_filename: str | None
    mime_type: str
    size_bytes: int
    processing_status: str
    error_code: str | None
    created_at: datetime
    content_text: str | None = None


class EvidenceListSchema(ResponseSchema):
    items: list[EvidenceSchema]


class ImageUploadSchema(ResponseSchema):
    created: list[EvidenceSchema]
    duplicates: list[EvidenceSchema]
    remaining_image_slots: int


class EvidenceContentSchema(ResponseSchema):
    kind: str
    content_type: str
    url: str | None
    expires_at: datetime | None
    expires_in_seconds: int | None
    text: str | None


class ProcessingSchema(ResponseSchema):
    case_id: UUID
    status: str
    processed_evidence_count: int
    field_count: int
    pending_question_count: int
    failed_evidence_count: int
