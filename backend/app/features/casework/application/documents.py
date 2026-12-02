from collections.abc import Sequence
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.casework.application.access import open_case, require_state
from app.features.casework.application.commands import IdempotencyContext
from app.features.casework.application.derived_data import (
    confirmed_fields,
    confirmed_transactions,
)
from app.features.casework.application.idempotent import run_idempotent
from app.features.casework.application.ports import Repositories
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.staging import staged_objects
from app.features.casework.application.views import (
    DocumentAccess,
    DocumentList,
    DocumentView,
)
from app.features.casework.domain.case_policy import DOCUMENT_STATES
from app.features.casework.domain.document_content import build_content
from app.features.casework.domain.records import GeneratedDocument
from app.features.casework.domain.snapshots import (
    DocumentTarget,
    SnapshotInputs,
    SnapshotTransaction,
    banks_in,
    build_snapshot,
    digest_snapshot,
    missing_inputs,
)
from app.features.casework.domain.states import (
    DOCUMENT_DISCLAIMER,
    SIGNED_URL_TTL_SECONDS,
    DocumentType,
)
from app.platform.pdf.renderer import PdfDocument, PdfSection

DOCUMENT_PREFIX = "documents"
PDF_CONTENT_TYPE = "application/pdf"
_TYPE_ORDER = {
    DocumentType.TRACE_REQUEST: 0,
    DocumentType.STATEMENT: 1,
    DocumentType.EVIDENCE_INDEX: 2,
}


def document_view(document: GeneratedDocument, *, is_stale: bool) -> DocumentView:
    return DocumentView(
        id=document.id,
        document_type=document.document_type.value,
        bank_name=document.bank_name,
        created_at=document.created_at,
        is_stale=is_stale,
    )


async def load_snapshot_inputs(repos: Repositories, case_id: UUID) -> SnapshotInputs:
    fields = confirmed_fields(await repos.fields.list(case_id))
    transactions = confirmed_transactions(await repos.transactions.list(case_id))
    entity_ids = [item.counterparty_entity_id for item in transactions if item.counterparty_entity_id]
    entities = await repos.entities.by_ids(entity_ids) if entity_ids else {}
    return SnapshotInputs(
        confirmed_fields=fields,
        transactions=[
            SnapshotTransaction(
                direction=item.direction,
                amount_vnd=item.amount_vnd,
                occurred_at=item.occurred_at,
                transaction_code=item.transaction_code,
                bank_name=item.bank_name,
                counterparty_name=item.counterparty_name,
                counterparty_masked=(
                    entities[item.counterparty_entity_id].masked_value
                    if item.counterparty_entity_id in entities
                    else None
                ),
            )
            for item in transactions
        ],
        evidence=await repos.evidence.list(case_id),
    )


def _plan_targets(types: Sequence[DocumentType], inputs: SnapshotInputs) -> list[DocumentTarget]:
    targets: list[DocumentTarget] = []
    for document_type in sorted(set(types), key=_TYPE_ORDER.__getitem__):
        if document_type is DocumentType.TRACE_REQUEST:
            banks = banks_in(inputs) or [None]
            targets.extend(DocumentTarget(document_type, bank) for bank in banks)
        else:
            targets.append(DocumentTarget(document_type, None))
    return targets


def _incomplete(missing: Sequence[str]) -> AppException:
    return AppException(
        ErrorCode.DOCUMENT_INPUT_INCOMPLETE,
        details=[
            ErrorDetail(field=field, code="FIELD_REQUIRED", message="Cần xác nhận dữ liệu này trước khi tạo tài liệu.")
            for field in dict.fromkeys(missing)
        ],
    )


async def create_documents(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    types: Sequence[DocumentType],
    idempotency: IdempotencyContext,
) -> DocumentList:
    payload = {"document_types": sorted(item.value for item in set(types))}
    async with staged_objects(runtime.storage) as staged, runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, DOCUMENT_STATES)

        async def produce() -> DocumentList:
            inputs = await load_snapshot_inputs(repos, case.id)
            planned = []
            missing: list[str] = []
            for target in _plan_targets(types, inputs):
                snapshot = build_snapshot(target, inputs)
                gaps = missing_inputs(target, snapshot)
                missing.extend(gaps)
                if not gaps:
                    planned.append((target, snapshot, digest_snapshot(snapshot)))
            if missing:
                raise _incomplete(missing)
            views: list[DocumentView] = []
            for target, snapshot, digest in planned:
                existing = await repos.documents.find(
                    case.id,
                    target.document_type.value,
                    target.bank_name,
                    digest,
                )
                if existing is not None:
                    views.append(document_view(existing, is_stale=False))
                    continue
                content = build_content(target.document_type, snapshot)
                rendered = await runtime.pdf.render(
                    PdfDocument(
                        title=content.title,
                        sections=[PdfSection(item.heading, item.lines) for item in content.sections],
                        footer=content.footer,
                    )
                )
                key = await staged.put(DOCUMENT_PREFIX, rendered, "pdf")
                document = GeneratedDocument(
                    id=runtime.new_id(),
                    case_id=case.id,
                    document_type=target.document_type,
                    bank_name=target.bank_name,
                    storage_key=key,
                    input_snapshot=snapshot,
                    snapshot_sha256=digest,
                    created_at=runtime.now(),
                )
                await repos.documents.add(document)
                views.append(document_view(document, is_stale=False))
            return DocumentList(items=tuple(views))

        return await run_idempotent(repos, idempotency, payload, DocumentList, 201, produce)


async def list_documents(runtime: Runtime, case_id: UUID, token: str) -> DocumentList:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        documents = await repos.documents.list(case.id)
        inputs = await load_snapshot_inputs(repos, case.id)
        views = []
        for document in documents:
            current = build_snapshot(DocumentTarget(document.document_type, document.bank_name), inputs)
            views.append(
                document_view(document, is_stale=digest_snapshot(current) != document.snapshot_sha256)
            )
        return DocumentList(items=tuple(views))


async def document_access(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    document_id: UUID,
) -> DocumentAccess:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        document = await repos.documents.get(case.id, document_id)
    if document is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    access = runtime.storage.signed_access(
        document.storage_key,
        SIGNED_URL_TTL_SECONDS,
        download_name=f"gio-vang-{document.document_type.value}.pdf",
    )
    return DocumentAccess(
        url=access.url,
        expires_at=access.expires_at,
        expires_in_seconds=access.expires_in_seconds,
        content_type=PDF_CONTENT_TYPE,
        disclaimer=DOCUMENT_DISCLAIMER,
    )
