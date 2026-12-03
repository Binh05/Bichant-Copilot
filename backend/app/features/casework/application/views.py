from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class CaseSummary:
    id: UUID
    status: str
    reporter_role: str
    expires_at: datetime
    allowed_actions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CaseCreated:
    case: CaseSummary
    access_token: str


@dataclass(frozen=True, slots=True)
class CaseProgress:
    image_count: int
    text_evidence_count: int
    pending_field_count: int
    pending_question_count: int
    document_count: int


@dataclass(frozen=True, slots=True)
class CaseDetail:
    id: UUID
    status: str
    reporter_role: str
    incident_summary: str | None
    incident_at: datetime | None
    urgent_score: int
    progress: CaseProgress
    expires_at: datetime
    allowed_actions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EvidenceView:
    id: UUID
    evidence_type: str
    original_filename: str | None
    mime_type: str
    size_bytes: int
    processing_status: str
    error_code: str | None
    created_at: datetime
    content_text: str | None = None


@dataclass(frozen=True, slots=True)
class ImageUploadResult:
    created: tuple[EvidenceView, ...]
    duplicates: tuple[EvidenceView, ...]
    remaining_image_slots: int


@dataclass(frozen=True, slots=True)
class EvidenceContent:
    kind: str
    content_type: str
    url: str | None
    expires_at: datetime | None
    expires_in_seconds: int | None
    text: str | None


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    case_id: UUID
    status: str
    processed_evidence_count: int
    field_count: int
    pending_question_count: int
    failed_evidence_count: int = 0


@dataclass(frozen=True, slots=True)
class FieldView:
    id: UUID
    evidence_id: UUID | None
    field_key: str
    raw_value: Any
    confidence: float | None
    status: str
    confirmed_value: Any | None
    confirmed_at: datetime | None
    version: int


@dataclass(frozen=True, slots=True)
class TransactionView:
    id: UUID
    evidence_id: UUID | None
    direction: str
    amount_vnd: int
    occurred_at: datetime
    transaction_code: str | None
    bank_name: str | None
    counterparty_name: str | None
    counterparty_account_masked: str | None
    is_confirmed: bool
    version: int
    transaction_code_evidence_id: UUID | None = None
    suggested_transaction_code: str | None = None


@dataclass(frozen=True, slots=True)
class ConflictView:
    field_key: str
    field_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class SourceImageView:
    evidence_id: UUID
    url: str
    expires_at: datetime
    expires_in_seconds: int


@dataclass(frozen=True, slots=True)
class ReaderNoteView:
    evidence_id: UUID
    kind: str
    message: str


@dataclass(frozen=True, slots=True)
class ReviewView:
    fields: tuple[FieldView, ...]
    transactions: tuple[TransactionView, ...]
    conflicts: tuple[ConflictView, ...]
    required_field_keys: tuple[str, ...]
    source_images: tuple[SourceImageView, ...] = ()
    notes: tuple[ReaderNoteView, ...] = ()


@dataclass(frozen=True, slots=True)
class QuestionView:
    id: UUID
    sequence_no: int
    question: str
    reason: str
    status: str
    answer: dict[str, Any] | None
    answered_at: datetime | None
    target_field: str | None = None
    transaction_ids: tuple[UUID, ...] = ()
    allow_upload: bool = False
    written_by: str = "rules"


@dataclass(frozen=True, slots=True)
class ReporterView:
    full_name: str
    phone: str
    address: str | None
    date_of_birth: str | None
    id_number: str | None
    id_issued_on: str | None
    id_issued_by: str | None


@dataclass(frozen=True, slots=True)
class TotalsView:
    total_outgoing_vnd: int
    total_incoming_vnd: int
    loss_vnd: int
    currency: str = "VND"


@dataclass(frozen=True, slots=True)
class TimelineView:
    transactions: tuple[TransactionView, ...]
    totals: TotalsView


@dataclass(frozen=True, slots=True)
class TransactionUpdateResult:
    transaction: TransactionView
    totals: TotalsView


@dataclass(frozen=True, slots=True)
class ConfirmResult:
    case: CaseDetail
    totals: TotalsView
    action_item_count: int


@dataclass(frozen=True, slots=True)
class SourceRefView:
    org: str
    label: str
    title: str
    url: str
    published: str


@dataclass(frozen=True, slots=True)
class ActionItemView:
    id: UUID
    rule_code: str
    title: str
    instructions: str
    priority: int
    due_at: datetime | None
    status: str
    completed_at: datetime | None
    version: int
    sources: tuple[SourceRefView, ...]


@dataclass(frozen=True, slots=True)
class NarrativeResult:
    items: tuple[ActionItemView, ...]
    activity: tuple[str, ...]
    planned_by: str | None


@dataclass(frozen=True, slots=True)
class DocumentView:
    id: UUID
    document_type: str
    bank_name: str | None
    created_at: datetime
    is_stale: bool


@dataclass(frozen=True, slots=True)
class DocumentAccess:
    url: str
    expires_at: datetime
    expires_in_seconds: int
    content_type: str
    disclaimer: str


@dataclass(frozen=True, slots=True)
class DocumentList:
    items: tuple[DocumentView, ...]
