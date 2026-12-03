from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from app.core.idempotency import IdempotencyClaim
from app.features.casework.domain.action_plan import ActionDraft, NarrativePlan
from app.features.casework.domain.document_content import DocumentContent
from app.features.casework.domain.gaps import QuestionDraft, QuestionInputs
from app.features.casework.domain.reader_notes import ReaderNote
from app.features.casework.domain.records import (
    ActionItem,
    Case,
    CaseEntityLink,
    Entity,
    Evidence,
    ExtractedField,
    FollowUpQuestion,
    GeneratedDocument,
    LinkedEntity,
    StoredCase,
    Transaction,
)
from app.features.casework.domain.states import (
    CaseStatus,
    DocumentType,
    EntityType,
    ProcessingStatus,
)
from app.features.casework.domain.support import SupportCriteria, SupportLink
from app.platform.llm.schemas import VisionCaseReading, VisionImage, VisionText


class CaseRepository(Protocol):
    async def add(self, case: Case, token_hash: bytes) -> None: ...

    async def load(self, case_id: UUID, *, lock: bool) -> StoredCase | None: ...

    async def save(self, case: Case) -> None: ...

    async def delete(self, case_id: UUID) -> None: ...

    async def expired_page(
        self,
        now: datetime,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[tuple[datetime, UUID]]: ...

    async def list_by_status(
        self,
        statuses: Sequence[CaseStatus],
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[Case]: ...


class EvidenceRepository(Protocol):
    async def add(self, evidence: Evidence) -> None: ...

    async def list(self, case_id: UUID) -> list[Evidence]: ...

    async def get(self, case_id: UUID, evidence_id: UUID) -> Evidence | None: ...

    async def set_processing(
        self,
        evidence_id: UUID,
        status: ProcessingStatus,
        error_code: str | None,
    ) -> None: ...

    async def set_reader_notes(self, evidence_id: UUID, notes: Sequence[ReaderNote]) -> None: ...

    async def delete(self, evidence_id: UUID) -> None: ...

    async def storage_keys(self, case_id: UUID) -> list[str]: ...


class FieldRepository(Protocol):
    async def add_many(self, fields: Sequence[ExtractedField]) -> None: ...

    async def list(self, case_id: UUID) -> list[ExtractedField]: ...

    async def get(self, case_id: UUID, field_id: UUID) -> ExtractedField | None: ...

    async def save(self, field: ExtractedField) -> ExtractedField: ...


class TransactionRepository(Protocol):
    async def add_many(self, transactions: Sequence[Transaction]) -> None: ...

    async def list(self, case_id: UUID) -> list[Transaction]: ...

    async def get(self, case_id: UUID, transaction_id: UUID) -> Transaction | None: ...

    async def save(self, transaction: Transaction) -> Transaction: ...

    async def delete_for_evidence(self, evidence_id: UUID) -> None: ...


class QuestionRepository(Protocol):
    async def add(self, question: FollowUpQuestion) -> None: ...

    async def list(self, case_id: UUID) -> list[FollowUpQuestion]: ...

    async def get(self, case_id: UUID, question_id: UUID) -> FollowUpQuestion | None: ...

    async def save(self, question: FollowUpQuestion) -> FollowUpQuestion: ...


class ActionItemRepository(Protocol):
    async def add_many(self, items: Sequence[ActionItem]) -> None: ...

    async def list(self, case_id: UUID) -> list[ActionItem]: ...

    async def get(self, case_id: UUID, item_id: UUID) -> ActionItem | None: ...

    async def save(self, item: ActionItem) -> ActionItem: ...

    async def delete_many(self, item_ids: Sequence[UUID]) -> None: ...


class DocumentRepository(Protocol):
    async def add(self, document: GeneratedDocument) -> None: ...

    async def list(self, case_id: UUID) -> list[GeneratedDocument]: ...

    async def get(self, case_id: UUID, document_id: UUID) -> GeneratedDocument | None: ...

    async def find(
        self,
        case_id: UUID,
        document_type: str,
        bank_name: str | None,
        snapshot_sha256: bytes,
    ) -> GeneratedDocument | None: ...

    async def storage_keys(self, case_id: UUID) -> list[str]: ...


class EntityRepository(Protocol):
    async def upsert(
        self,
        entity_type: EntityType,
        fingerprint: bytes,
        masked_value: str,
    ) -> Entity: ...

    async def by_ids(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]: ...

    async def replace_links(self, case_id: UUID, links: Sequence[CaseEntityLink]) -> None: ...

    async def linked(self, case_id: UUID) -> list[LinkedEntity]: ...

    async def linked_entity_ids(self, case_id: UUID) -> list[UUID]: ...
    async def delete_orphans(self, entity_ids: Sequence[UUID]) -> list[UUID]: ...


class GraphRepository(Protocol):
    async def find_entity(self, entity_type: EntityType, fingerprint: bytes) -> Entity | None: ...

    async def cases_by_ids(self, case_ids: Sequence[UUID]) -> list[Case]: ...

    async def links_for_entities(
        self,
        entity_ids: Sequence[UUID],
        criteria: SupportCriteria,
    ) -> list[SupportLink]: ...

    async def links_for_cases(
        self,
        case_ids: Sequence[UUID],
        criteria: SupportCriteria,
    ) -> list[SupportLink]: ...

    async def confirmed_transactions(self, case_ids: Sequence[UUID]) -> list[Transaction]: ...


class IdempotencyPort(Protocol):
    async def claim(
        self,
        *,
        principal: str,
        method: str,
        path: str,
        key: str,
        payload: Any,
    ) -> IdempotencyClaim: ...

    async def record(self, claim: IdempotencyClaim, status_code: int, body: Any) -> None: ...


@dataclass(frozen=True, slots=True)
class Repositories:
    cases: CaseRepository
    evidence: EvidenceRepository
    fields: FieldRepository
    transactions: TransactionRepository
    questions: QuestionRepository
    action_items: ActionItemRepository
    documents: DocumentRepository
    entities: EntityRepository
    graph: GraphRepository
    idempotency: IdempotencyPort


class TransactionScope(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[Repositories]: ...


class VisionPort(Protocol):
    async def read_case(
        self,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText] = (),
    ) -> VisionCaseReading: ...


class QuestionChooser(Protocol):
    async def choose(self, inputs: QuestionInputs, *, now: datetime) -> tuple[QuestionDraft, ...]: ...


class ActionPlanner(Protocol):
    def default_plan(
        self,
        transactions: Sequence[Transaction],
        *,
        claimed_receipt: bool,
        now: datetime,
    ) -> list[ActionDraft]: ...

    async def narrative_plan(
        self,
        case: Case,
        transactions: Sequence[Transaction],
        *,
        claimed_receipt: bool,
        story: str,
        now: datetime,
    ) -> NarrativePlan: ...


class DocumentWriter(Protocol):
    def content(
        self,
        document_type: DocumentType,
        snapshot: Mapping[str, Any],
        now: datetime,
    ) -> DocumentContent: ...


CaseDeletionObserver = Callable[[tuple[UUID, ...]], Awaitable[None]]


class TokenIssuer(Protocol):
    def issue(self, nonce: bytes) -> str: ...
