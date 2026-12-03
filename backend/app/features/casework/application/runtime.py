import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.features.casework.application.ports import (
    ActionPlanner,
    DocumentWriter,
    QuestionChooser,
    TokenIssuer,
    TransactionScope,
    VisionPort,
)
from app.platform.pdf.renderer import PdfRenderer
from app.platform.storage.base import FileStorage

NONCE_BYTES = 32


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_nonce() -> bytes:
    return secrets.token_bytes(NONCE_BYTES)


@dataclass(frozen=True, slots=True)
class Runtime:
    transaction: TransactionScope
    storage: FileStorage
    vision: VisionPort
    pdf: PdfRenderer
    tokens: TokenIssuer
    fingerprint: Callable[[str], bytes]
    planner: ActionPlanner
    writer: DocumentWriter
    chooser: QuestionChooser
    now: Callable[[], datetime] = utc_now
    new_id: Callable[[], UUID] = uuid4
    new_nonce: Callable[[], bytes] = field(default=new_nonce)
