from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.features.casework.domain.action_plan import SourceRefValue
from app.features.casework.domain.reader_notes import ReaderNote
from app.features.casework.domain.states import (
    ActionStatus,
    CaseStatus,
    Direction,
    DocumentType,
    EntityRole,
    EntityType,
    EvidenceType,
    FieldStatus,
    LinkSource,
    ProcessingStatus,
    QuestionAuthor,
    QuestionStatus,
    QuestionTarget,
    ReporterRole,
)


@dataclass(frozen=True, slots=True)
class Case:
    id: UUID
    status: CaseStatus
    reporter_role: ReporterRole
    helper_info: dict[str, Any] | None
    incident_summary: str | None
    incident_at: datetime | None
    urgent_score: int
    consent_version: str
    consented_at: datetime
    created_at: datetime
    updated_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class StoredCase:
    case: Case
    token_hash: bytes


@dataclass(frozen=True, slots=True)
class Evidence:
    id: UUID
    case_id: UUID
    evidence_type: EvidenceType
    original_filename: str | None
    mime_type: str
    size_bytes: int
    sha256: bytes
    storage_key: str | None
    content_text: str | None
    processing_status: ProcessingStatus
    error_code: str | None
    created_at: datetime
    reader_notes: tuple[ReaderNote, ...] = ()


@dataclass(frozen=True, slots=True)
class ExtractedField:
    id: UUID
    case_id: UUID
    evidence_id: UUID | None
    field_key: str
    raw_value: Any
    confidence: float | None
    status: FieldStatus
    confirmed_value: Any | None
    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int


@dataclass(frozen=True, slots=True)
class Transaction:
    id: UUID
    case_id: UUID
    evidence_id: UUID | None
    counterparty_entity_id: UUID | None
    direction: Direction
    amount_vnd: int
    occurred_at: datetime
    transaction_code: str | None
    bank_name: str | None
    counterparty_name: str | None
    is_confirmed: bool
    created_at: datetime
    updated_at: datetime
    version: int
    transaction_code_evidence_id: UUID | None = None
    suggested_transaction_code: str | None = None


@dataclass(frozen=True, slots=True)
class FollowUpQuestion:
    id: UUID
    case_id: UUID
    sequence_no: int
    question: str
    reason: str
    answer: dict[str, Any] | None
    status: QuestionStatus
    answered_at: datetime | None
    created_at: datetime
    target_field: QuestionTarget | None = None
    target_transaction_ids: tuple[UUID, ...] = ()
    gap_code: str | None = None
    allow_upload: bool = False
    written_by: QuestionAuthor = QuestionAuthor.RULES


@dataclass(frozen=True, slots=True)
class ActionItem:
    id: UUID
    case_id: UUID
    rule_code: str
    title: str
    instructions: str
    priority: int
    due_at: datetime | None
    status: ActionStatus
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int
    sources: tuple[SourceRefValue, ...] = ()


@dataclass(frozen=True, slots=True)
class GeneratedDocument:
    id: UUID
    case_id: UUID
    document_type: DocumentType
    bank_name: str | None
    storage_key: str
    input_snapshot: dict[str, Any]
    snapshot_sha256: bytes
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Entity:
    id: UUID
    entity_type: EntityType
    fingerprint: bytes
    masked_value: str


@dataclass(frozen=True, slots=True)
class CaseEntityLink:
    case_id: UUID
    entity_id: UUID
    role: EntityRole
    source_type: LinkSource
    first_seen_at: datetime | None


@dataclass(frozen=True, slots=True)
class LinkedEntity:
    link: CaseEntityLink
    entity: Entity
