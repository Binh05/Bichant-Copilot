from __future__ import annotations

import base64
import copy
import hashlib
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from giovang_agent.llm import LLMClient, LLMConfigError

from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency import (
    IdempotencyClaim,
    StoredResponse,
    hash_idempotency_scope,
    hash_request_payload,
)
from app.core.security import CASE_TOKEN_PREFIX
from app.features.casework.application.ports import Repositories
from app.features.casework.application.runtime import Runtime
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
from app.features.casework.domain.states import CaseStatus, EntityType, ProcessingStatus
from app.features.casework.domain.support import SupportCriteria, SupportLink
from app.features.casework.infrastructure.agent_documents import LibraryDocumentWriter
from app.features.casework.infrastructure.agent_plan import LibraryActionPlanner
from app.features.casework.infrastructure.agent_questions import LibraryQuestionChooser
from app.platform.llm.schemas import (
    VisionCaseReading,
    VisionExtraction,
    VisionImage,
    VisionNote,
    VisionText,
)
from app.platform.pdf.renderer import PdfDocument
from app.platform.storage.base import (
    MAX_SIGNED_TTL_SECONDS,
    SignedAccess,
    new_storage_key,
)

START = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)


@dataclass
class State:
    cases: dict[UUID, tuple[Case, bytes]] = field(default_factory=dict)
    evidence: dict[UUID, Evidence] = field(default_factory=dict)
    fields: dict[UUID, ExtractedField] = field(default_factory=dict)
    transactions: dict[UUID, Transaction] = field(default_factory=dict)
    questions: dict[UUID, FollowUpQuestion] = field(default_factory=dict)
    action_items: dict[UUID, ActionItem] = field(default_factory=dict)
    documents: dict[UUID, GeneratedDocument] = field(default_factory=dict)
    entities: dict[UUID, Entity] = field(default_factory=dict)
    links: list[CaseEntityLink] = field(default_factory=list)
    idempotency: dict[bytes, tuple[bytes, int, Any]] = field(default_factory=dict)


class Clock:
    def __init__(self) -> None:
        self.current = START

    def __call__(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


class MemoryStore:
    def __init__(self) -> None:
        self.state = State()
        self.fail_on: str | None = None
        self.commits = 0
        self.open_transactions = 0
        self.case_loads: list[bool] = []


def _ordered(items: Sequence[Any], key: Callable[[Any], Any]) -> list[Any]:
    return sorted(items, key=key)


class MemoryCases:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, case: Case, token_hash: bytes) -> None:
        self.store.state.cases[case.id] = (case, token_hash)

    async def load(self, case_id: UUID, *, lock: bool) -> StoredCase | None:
        self.store.case_loads.append(lock)
        entry = self.store.state.cases.get(case_id)
        return None if entry is None else StoredCase(case=entry[0], token_hash=entry[1])

    async def save(self, case: Case) -> None:
        self.store.state.cases[case.id] = (case, self.store.state.cases[case.id][1])

    async def delete(self, case_id: UUID) -> None:
        if self.store.fail_on == "cases.delete":
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE)
        state = self.store.state
        state.cases.pop(case_id, None)
        for table in (state.evidence, state.fields, state.transactions, state.questions, state.action_items, state.documents):
            for key in [key for key, value in table.items() if value.case_id == case_id]:
                del table[key]
        state.links = [link for link in state.links if link.case_id != case_id]

    async def expired_page(
        self,
        now: datetime,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[tuple[datetime, UUID]]:
        keys = [(case.expires_at, case.id) for case, _ in self.store.state.cases.values() if case.expires_at <= now]
        keys = _ordered(keys, lambda key: (key[0], str(key[1])))
        if after is not None:
            keys = [key for key in keys if (key[0], str(key[1])) > (after[0], str(after[1]))]
        return keys[:limit]

    async def list_by_status(
        self,
        statuses: Sequence[CaseStatus],
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[Case]:
        cases = [case for case, _ in self.store.state.cases.values() if case.status in statuses]
        cases = _ordered(cases, lambda case: (case.created_at, str(case.id)))
        if after is not None:
            cases = [case for case in cases if (case.created_at, str(case.id)) > (after[0], str(after[1]))]
        return cases[:limit]


class MemoryEvidence:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, evidence: Evidence) -> None:
        if self.store.fail_on == "evidence.add":
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE)
        self.store.state.evidence[evidence.id] = evidence

    async def list(self, case_id: UUID) -> list[Evidence]:
        items = [item for item in self.store.state.evidence.values() if item.case_id == case_id]
        return _ordered(items, lambda item: (item.created_at, str(item.id)))

    async def get(self, case_id: UUID, evidence_id: UUID) -> Evidence | None:
        item = self.store.state.evidence.get(evidence_id)
        return item if item is not None and item.case_id == case_id else None

    async def set_processing(self, evidence_id: UUID, status: ProcessingStatus, error_code: str | None) -> None:
        item = self.store.state.evidence.get(evidence_id)
        if item is not None:
            self.store.state.evidence[evidence_id] = replace(item, processing_status=status, error_code=error_code)

    async def set_reader_notes(self, evidence_id: UUID, notes: Sequence[ReaderNote]) -> None:
        item = self.store.state.evidence.get(evidence_id)
        if item is not None:
            self.store.state.evidence[evidence_id] = replace(item, reader_notes=tuple(notes))

    async def delete(self, evidence_id: UUID) -> None:
        state = self.store.state
        state.evidence.pop(evidence_id, None)
        for key in [key for key, value in state.fields.items() if value.evidence_id == evidence_id]:
            del state.fields[key]
        for key, value in list(state.transactions.items()):
            if value.evidence_id == evidence_id:
                state.transactions[key] = replace(value, evidence_id=None)

    async def storage_keys(self, case_id: UUID) -> list[str]:
        return [item.storage_key for item in await self.list(case_id) if item.storage_key]


class MemoryFields:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add_many(self, fields: Sequence[ExtractedField]) -> None:
        for item in fields:
            self.store.state.fields[item.id] = item

    async def list(self, case_id: UUID) -> list[ExtractedField]:
        items = [item for item in self.store.state.fields.values() if item.case_id == case_id]
        return _ordered(items, lambda item: (item.created_at, item.field_key, str(item.id)))

    async def get(self, case_id: UUID, field_id: UUID) -> ExtractedField | None:
        item = self.store.state.fields.get(field_id)
        return item if item is not None and item.case_id == case_id else None

    async def save(self, field_: ExtractedField) -> ExtractedField:
        stored = self.store.state.fields[field_.id]
        saved = replace(
            stored,
            status=field_.status,
            confirmed_value=field_.confirmed_value,
            confirmed_at=field_.confirmed_at,
            version=stored.version + 1,
        )
        self.store.state.fields[field_.id] = saved
        return saved


class MemoryTransactions:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add_many(self, transactions: Sequence[Transaction]) -> None:
        for item in transactions:
            self.store.state.transactions[item.id] = item

    async def list(self, case_id: UUID) -> list[Transaction]:
        items = [item for item in self.store.state.transactions.values() if item.case_id == case_id]
        return _ordered(items, lambda item: (item.occurred_at, str(item.id)))

    async def get(self, case_id: UUID, transaction_id: UUID) -> Transaction | None:
        item = self.store.state.transactions.get(transaction_id)
        return item if item is not None and item.case_id == case_id else None

    async def save(self, transaction: Transaction) -> Transaction:
        stored = self.store.state.transactions[transaction.id]
        saved = replace(transaction, version=stored.version + 1, created_at=stored.created_at)
        self.store.state.transactions[transaction.id] = saved
        return saved

    async def delete_for_evidence(self, evidence_id: UUID) -> None:
        state = self.store.state
        for key in [key for key, value in state.transactions.items() if value.evidence_id == evidence_id]:
            del state.transactions[key]
        for transaction in list(state.transactions.values()):
            if transaction.transaction_code_evidence_id == evidence_id:
                await self.save(replace(
                    transaction,
                    transaction_code=transaction.transaction_code if transaction.is_confirmed else None,
                    transaction_code_evidence_id=None,
                    suggested_transaction_code=None,
                ))


class MemoryQuestions:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, question: FollowUpQuestion) -> None:
        self.store.state.questions[question.id] = question

    async def list(self, case_id: UUID) -> list[FollowUpQuestion]:
        items = [item for item in self.store.state.questions.values() if item.case_id == case_id]
        return _ordered(items, lambda item: item.sequence_no)

    async def get(self, case_id: UUID, question_id: UUID) -> FollowUpQuestion | None:
        item = self.store.state.questions.get(question_id)
        return item if item is not None and item.case_id == case_id else None

    async def save(self, question: FollowUpQuestion) -> FollowUpQuestion:
        self.store.state.questions[question.id] = question
        return question


class MemoryActionItems:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add_many(self, items: Sequence[ActionItem]) -> None:
        for item in items:
            self.store.state.action_items[item.id] = item

    async def list(self, case_id: UUID) -> list[ActionItem]:
        items = [item for item in self.store.state.action_items.values() if item.case_id == case_id]
        return _ordered(items, lambda item: (-item.priority, str(item.id)))

    async def get(self, case_id: UUID, item_id: UUID) -> ActionItem | None:
        item = self.store.state.action_items.get(item_id)
        return item if item is not None and item.case_id == case_id else None

    async def save(self, item: ActionItem) -> ActionItem:
        stored = self.store.state.action_items[item.id]
        saved = replace(item, version=stored.version + 1)
        self.store.state.action_items[item.id] = saved
        return saved

    async def delete_many(self, item_ids: Sequence[UUID]) -> None:
        for item_id in item_ids:
            self.store.state.action_items.pop(item_id, None)


class MemoryDocuments:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, document: GeneratedDocument) -> None:
        self.store.state.documents[document.id] = document

    async def list(self, case_id: UUID) -> list[GeneratedDocument]:
        items = [item for item in self.store.state.documents.values() if item.case_id == case_id]
        return _ordered(items, lambda item: (item.created_at, str(item.id)))

    async def get(self, case_id: UUID, document_id: UUID) -> GeneratedDocument | None:
        item = self.store.state.documents.get(document_id)
        return item if item is not None and item.case_id == case_id else None

    async def find(
        self,
        case_id: UUID,
        document_type: str,
        bank_name: str | None,
        snapshot_sha256: bytes,
    ) -> GeneratedDocument | None:
        for item in await self.list(case_id):
            if (
                item.document_type.value == document_type
                and item.bank_name == bank_name
                and item.snapshot_sha256 == snapshot_sha256
            ):
                return item
        return None

    async def storage_keys(self, case_id: UUID) -> list[str]:
        return [item.storage_key for item in await self.list(case_id)]


class MemoryEntities:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def upsert(self, entity_type: EntityType, fingerprint: bytes, masked_value: str) -> Entity:
        for entity in self.store.state.entities.values():
            if entity.entity_type is entity_type and entity.fingerprint == fingerprint:
                return entity
        entity = Entity(id=uuid4(), entity_type=entity_type, fingerprint=fingerprint, masked_value=masked_value)
        self.store.state.entities[entity.id] = entity
        return entity

    async def by_ids(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]:
        return {key: self.store.state.entities[key] for key in entity_ids if key in self.store.state.entities}

    async def replace_links(self, case_id: UUID, links: Sequence[CaseEntityLink]) -> None:
        state = self.store.state
        state.links = [link for link in state.links if link.case_id != case_id] + list(links)

    async def linked(self, case_id: UUID) -> list[LinkedEntity]:
        return [
            LinkedEntity(link=link, entity=self.store.state.entities[link.entity_id])
            for link in self.store.state.links
            if link.case_id == case_id
        ]

    async def linked_entity_ids(self, case_id: UUID) -> list[UUID]:
        return list(dict.fromkeys(link.entity_id for link in self.store.state.links if link.case_id == case_id))

    async def delete_orphans(self, entity_ids: Sequence[UUID]) -> list[UUID]:
        state = self.store.state
        linked = {link.entity_id for link in state.links}
        removable = sorted(key for key in set(entity_ids) if key in state.entities and key not in linked)
        for key in removable:
            del state.entities[key]
        return removable


class MemoryGraph:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def _supporting(self, criteria: SupportCriteria) -> list[SupportLink]:
        state = self.store.state
        links: list[SupportLink] = []
        for link in state.links:
            entry = state.cases.get(link.case_id)
            if entry is None:
                continue
            case = entry[0]
            if (
                case.status in criteria.case_statuses
                and case.expires_at > criteria.now
                and link.role in criteria.roles
                and link.source_type in criteria.sources
            ):
                links.append(SupportLink(link.case_id, link.entity_id, link.role))
        return _ordered(links, lambda item: (str(item.case_id), str(item.entity_id), item.role.value))

    async def find_entity(self, entity_type: EntityType, fingerprint: bytes) -> Entity | None:
        for entity in self.store.state.entities.values():
            if entity.entity_type is entity_type and entity.fingerprint == fingerprint:
                return entity
        return None

    async def cases_by_ids(self, case_ids: Sequence[UUID]) -> list[Case]:
        cases = [self.store.state.cases[key][0] for key in case_ids if key in self.store.state.cases]
        return _ordered(cases, lambda case: (case.created_at, str(case.id)))

    async def links_for_entities(self, entity_ids: Sequence[UUID], criteria: SupportCriteria) -> list[SupportLink]:
        wanted = set(entity_ids)
        return [link for link in self._supporting(criteria) if link.entity_id in wanted]

    async def links_for_cases(self, case_ids: Sequence[UUID], criteria: SupportCriteria) -> list[SupportLink]:
        wanted = set(case_ids)
        return [link for link in self._supporting(criteria) if link.case_id in wanted]

    async def confirmed_transactions(self, case_ids: Sequence[UUID]) -> list[Transaction]:
        wanted = set(case_ids)
        items = [
            item
            for item in self.store.state.transactions.values()
            if item.case_id in wanted and item.is_confirmed
        ]
        return _ordered(items, lambda item: (str(item.case_id), item.occurred_at, str(item.id)))


class MemoryIdempotency:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def claim(self, *, principal: str, method: str, path: str, key: str, payload: Any) -> IdempotencyClaim:
        scope_hash = hash_idempotency_scope(principal, method, path, key)
        request_hash = hash_request_payload(payload)
        existing = self.store.state.idempotency.get(scope_hash)
        if existing is None:
            return IdempotencyClaim(scope_hash=scope_hash, request_hash=request_hash, replay=None)
        if existing[0] != request_hash:
            raise AppException(ErrorCode.IDEMPOTENCY_KEY_REUSED)
        return IdempotencyClaim(
            scope_hash=scope_hash,
            request_hash=request_hash,
            replay=StoredResponse(status_code=existing[1], body=copy.deepcopy(existing[2])),
        )

    async def record(self, claim: IdempotencyClaim, status_code: int, body: Any) -> None:
        self.store.state.idempotency[claim.scope_hash] = (claim.request_hash, status_code, copy.deepcopy(body))


class MemoryScope:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def __call__(self) -> AbstractAsyncContextManager[Repositories]:
        return self._open()

    @asynccontextmanager
    async def _open(self) -> AsyncIterator[Repositories]:
        saved = copy.deepcopy(self.store.state)
        self.store.open_transactions += 1
        try:
            yield Repositories(
                cases=MemoryCases(self.store),
                evidence=MemoryEvidence(self.store),
                fields=MemoryFields(self.store),
                transactions=MemoryTransactions(self.store),
                questions=MemoryQuestions(self.store),
                action_items=MemoryActionItems(self.store),
                documents=MemoryDocuments(self.store),
                entities=MemoryEntities(self.store),
                graph=MemoryGraph(self.store),
                idempotency=MemoryIdempotency(self.store),
            )
        except BaseException:
            self.store.state = saved
            raise
        finally:
            self.store.open_transactions -= 1
        self.store.commits += 1


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_delete = False
        self.fail_keys: set[str] = set()
        self.delete_calls: list[str] = []
        self.fail_put_after: int | None = None
        self.puts = 0

    async def put(self, prefix: str, data: bytes, extension: str) -> str:
        if self.fail_put_after is not None and self.puts >= self.fail_put_after:
            raise AppException(ErrorCode.STORAGE_UNAVAILABLE)
        key = new_storage_key(prefix, extension)
        self.objects[key] = data
        self.puts += 1
        return key

    async def read(self, key: str) -> bytes:
        try:
            return self.objects[key]
        except KeyError as exc:
            raise AppException(ErrorCode.STORAGE_UNAVAILABLE) from exc

    async def delete(self, key: str) -> None:
        self.delete_calls.append(key)
        if self.fail_delete or key in self.fail_keys:
            raise AppException(ErrorCode.STORAGE_DELETE_FAILED)
        self.objects.pop(key, None)

    def signed_access(
        self,
        key: str,
        ttl_seconds: int = MAX_SIGNED_TTL_SECONDS,
        download_name: str | None = None,
    ) -> SignedAccess:
        ttl = min(ttl_seconds, MAX_SIGNED_TTL_SECONDS)
        return SignedAccess(
            url=f"https://files.test/{secrets.token_hex(8)}",
            expires_at=START + timedelta(seconds=ttl),
            expires_in_seconds=ttl,
        )


@dataclass(frozen=True)
class VisionCall:
    case_id: str
    images: tuple[tuple[str, int, str], ...]
    new_ids: frozenset[str]
    texts: tuple[tuple[str, str], ...] = ()

    @property
    def mime_types(self) -> list[str]:
        return [mime_type for _, _, mime_type in self.images]


class FakeVision:
    def __init__(self, output: VisionExtraction | AppException | None = None) -> None:
        self.output = output
        self.scripts: dict[bytes, VisionExtraction] = {}
        self.unreadable: set[bytes] = set()
        self.claimed_receipts: dict[bytes, int | None] = {}
        self.text_scripts: dict[str, VisionExtraction] = {}
        self.calls: list[VisionCall] = []
        self.store: MemoryStore | None = None
        self.open_transactions_during_read: list[int] = []
        self.during_read: Callable[[], Awaitable[None]] | None = None

    async def read_case(
        self,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText] = (),
    ) -> VisionCaseReading:
        self.calls.append(
            VisionCall(
                case_id=case_id,
                images=tuple((image.evidence_id, len(image.data), image.mime_type) for image in images),
                new_ids=frozenset(new_ids),
                texts=tuple((item.evidence_id, item.text) for item in texts),
            )
        )
        if self.store is not None:
            self.open_transactions_during_read.append(self.store.open_transactions)
        if self.during_read is not None:
            hook, self.during_read = self.during_read, None
            await hook()
        if self.output is None:
            raise AppException(ErrorCode.MODEL_UNAVAILABLE)
        if isinstance(self.output, AppException):
            raise self.output
        fresh = [image for image in images if image.evidence_id in new_ids]
        fresh_texts = [item for item in texts if item.evidence_id in new_ids and item.text in self.text_scripts]
        return VisionCaseReading(
            items={
                **{
                    image.evidence_id: self.scripts.get(image.data, self.output)
                    for image in fresh
                    if image.data not in self.unreadable
                },
                **{item.evidence_id: self.text_scripts[item.text] for item in fresh_texts},
            },
            notes=[
                VisionNote(
                    evidence_id=image.evidence_id,
                    kind="claimed_receipt",
                    amount_vnd=self.claimed_receipts[image.data],
                )
                for image in images
                if image.data in self.claimed_receipts
            ],
            unreadable=[image.evidence_id for image in fresh if image.data in self.unreadable],
        )


class FakePdf:
    def __init__(self) -> None:
        self.rendered: list[PdfDocument] = []
        self.fail = False

    async def render(self, document: PdfDocument) -> bytes:
        if self.fail:
            raise AppException(ErrorCode.SERVICE_UNAVAILABLE)
        self.rendered.append(document)
        return b"%PDF-1.7 fake " + document.title.encode("utf-8")


class FakeTokens:
    def issue(self, nonce: bytes) -> str:
        digest = hashlib.sha256(b"test-token" + nonce).digest()
        return CASE_TOKEN_PREFIX + base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def fake_fingerprint(value: str) -> bytes:
    return hashlib.sha256(b"fingerprint:" + value.encode("utf-8")).digest()


def no_model_client() -> LLMClient:
    raise LLMConfigError("tests do not call a model")


class SilentChooser:
    def __init__(self) -> None:
        self.calls: list[QuestionInputs] = []

    async def choose(self, inputs: QuestionInputs, *, now: datetime) -> tuple[QuestionDraft, ...]:
        self.calls.append(inputs)
        return ()


def template_chooser() -> LibraryQuestionChooser:
    return LibraryQuestionChooser(client_factory=no_model_client)


class SwitchableChooser:
    def __init__(self) -> None:
        self.delegate: Any = SilentChooser()

    async def choose(self, inputs: QuestionInputs, *, now: datetime) -> tuple[QuestionDraft, ...]:
        return tuple(await self.delegate.choose(inputs, now=now))


@dataclass
class World:
    store: MemoryStore
    storage: MemoryStorage
    vision: FakeVision
    pdf: FakePdf
    clock: Clock
    runtime: Runtime
    chooser: SwitchableChooser = field(default_factory=SwitchableChooser)


def build_world(vision_output: VisionExtraction | AppException | None = None) -> World:
    store = MemoryStore()
    storage = MemoryStorage()
    vision = FakeVision(vision_output)
    pdf = FakePdf()
    clock = Clock()
    vision.store = store
    chooser = SwitchableChooser()
    runtime = Runtime(
        transaction=MemoryScope(store),
        storage=storage,
        vision=vision,
        pdf=pdf,
        tokens=FakeTokens(),
        fingerprint=fake_fingerprint,
        planner=LibraryActionPlanner(),
        writer=LibraryDocumentWriter(),
        chooser=chooser,
        now=clock,
    )
    return World(store=store, storage=storage, vision=vision, pdf=pdf, clock=clock, runtime=runtime, chooser=chooser)
