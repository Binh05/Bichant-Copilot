from datetime import timedelta
from enum import StrEnum
from typing import Final


class CaseStatus(StrEnum):
    CREATED = "created"
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    NEEDS_FOLLOWUP = "needs_followup"
    CONFIRMED = "confirmed"
    READY = "ready"
    CLOSED = "closed"


class ReporterRole(StrEnum):
    VICTIM = "victim"
    HELPER = "helper"


class EvidenceType(StrEnum):
    IMAGE = "image"
    TEXT = "text"


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class FieldStatus(StrEnum):
    EXTRACTED = "extracted"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    CONFLICT = "conflict"


class Direction(StrEnum):
    OUTGOING = "outgoing"
    INCOMING = "incoming"


class QuestionStatus(StrEnum):
    PENDING = "pending"
    ANSWERED = "answered"
    SKIPPED = "skipped"


class QuestionTarget(StrEnum):
    AMOUNT_VND = "amount_vnd"
    OCCURRED_AT = "occurred_at"
    TRANSACTION_CODE = "transaction_code"
    BANK_NAME = "bank_name"
    COUNTERPARTY_ACCOUNT = "counterparty_account"
    DIRECTION = "direction"
    ROLE = "role"


class QuestionAuthor(StrEnum):
    AI = "ai"
    RULES = "rules"


class ActionStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    SKIPPED = "skipped"


class DocumentType(StrEnum):
    TRACE_REQUEST = "trace_request"
    STATEMENT = "statement"
    EVIDENCE_INDEX = "evidence_index"


class EntityType(StrEnum):
    BANK_ACCOUNT = "bank_account"
    PHONE = "phone"
    URL = "url"


class EntityRole(StrEnum):
    RECIPIENT = "recipient"
    SENDER = "sender"
    CONTACT = "contact"
    MENTIONED = "mentioned"


class LinkSource(StrEnum):
    TRANSACTION = "transaction"
    EVIDENCE = "evidence"
    CONFIRMED_FIELD = "confirmed_field"


CASE_TTL: Final = timedelta(hours=24)
MAX_IMAGES_PER_CASE: Final = 10
MAX_IMAGE_BYTES: Final = 5 * 1024 * 1024
MAX_IMAGE_PIXELS: Final = 40_000_000
MAX_IMAGE_SIDE: Final = 20_000
MAX_TEXT_BYTES: Final = 100 * 1024
MAX_FILENAME_LENGTH: Final = 255
MAX_FOLLOW_UP_QUESTIONS: Final = 3
MAX_AMOUNT_VND: Final = 10_000_000_000_000
SIGNED_URL_TTL_SECONDS: Final = 300
DOCUMENT_DISCLAIMER: Final = (
    "Tài liệu do Giờ Vàng hỗ trợ soạn, chưa phải đơn đã được gửi hoặc tiếp nhận chính thức."
)
