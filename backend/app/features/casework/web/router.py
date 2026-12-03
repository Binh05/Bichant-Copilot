from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response

from app.core.rate_limit import limit_public
from app.core.responses import ApiResponse, success_response
from app.core.security import require_case_token
from app.features.casework.application import (
    action_items,
    confirm_case,
    create_case,
    delete_case,
    documents,
    evidence_delete,
    evidence_read,
    evidence_upload,
    follow_ups,
    narrative,
    processing,
    read_case,
    reporter,
    review,
    timeline,
)
from app.features.casework.application.commands import IdempotencyContext, ImageUpload
from app.features.casework.application.ports import CaseDeletionObserver
from app.features.casework.application.runtime import Runtime
from app.features.casework.domain.etag import format_etag
from app.features.casework.web.dependencies import (
    case_idempotency,
    get_case_deletion_observer,
    get_runtime,
    public_idempotency,
    read_image_uploads,
)
from app.features.casework.web.schemas.action_items import (
    ActionItemListSchema,
    ActionItemPatchRequest,
    ActionItemSchema,
)
from app.features.casework.web.schemas.cases import (
    CaseCreatedSchema,
    CaseDetailSchema,
    CreateCaseRequest,
)
from app.features.casework.web.schemas.common import DeletedSchema
from app.features.casework.web.schemas.documents import (
    CreateDocumentsRequest,
    DocumentAccessSchema,
    DocumentListSchema,
)
from app.features.casework.web.schemas.evidence import (
    EvidenceContentSchema,
    EvidenceListSchema,
    EvidenceSchema,
    ImageUploadSchema,
    ProcessingSchema,
    TextEvidenceRequest,
)
from app.features.casework.web.schemas.narrative import (
    NarrativeRequest,
    NarrativeSchema,
)
from app.features.casework.web.schemas.review import (
    AnswerRequest,
    FieldDecisionRequest,
    FieldSchema,
    QuestionListSchema,
    QuestionSchema,
    ReporterRequest,
    ReporterSchema,
    ReviewSchema,
)
from app.features.casework.web.schemas.timeline import (
    ConfirmSchema,
    TimelineSchema,
    TransactionCreateRequest,
    TransactionPatchRequest,
    TransactionUpdateSchema,
)

router = APIRouter(tags=["casework"])

Token = Annotated[str, Depends(require_case_token)]
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
DeletionObserverDep = Annotated[CaseDeletionObserver, Depends(get_case_deletion_observer)]
IfMatch = Annotated[str | None, Header(alias="If-Match")]
CaseId = UUID


@router.post(
    "/cases",
    status_code=201,
    response_model=ApiResponse[CaseCreatedSchema],
    dependencies=[Depends(limit_public("cases:create"))],
)
async def create_case_endpoint(
    request: Request,
    payload: CreateCaseRequest,
    runtime: RuntimeDep,
    idempotency: Annotated[IdempotencyContext, Depends(public_idempotency)],
) -> ApiResponse[CaseCreatedSchema]:
    created = await create_case.create_case(runtime, payload.to_command(), idempotency)
    return success_response(request, CaseCreatedSchema.model_validate(created))


@router.get("/cases/{case_id}", response_model=ApiResponse[CaseDetailSchema])
async def get_case_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[CaseDetailSchema]:
    detail = await read_case.read_case(runtime, case_id, token)
    return success_response(request, CaseDetailSchema.model_validate(detail))


@router.delete("/cases/{case_id}", response_model=ApiResponse[DeletedSchema])
async def delete_case_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
    observer: DeletionObserverDep,
) -> ApiResponse[DeletedSchema]:
    await delete_case.delete_case_and_notify(runtime, observer, case_id, token)
    return success_response(request, DeletedSchema())


@router.post(
    "/cases/{case_id}/evidence/images",
    status_code=201,
    response_model=ApiResponse[ImageUploadSchema],
)
async def upload_images_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
    uploads: Annotated[list[ImageUpload], Depends(read_image_uploads)],
) -> ApiResponse[ImageUploadSchema]:
    result = await evidence_upload.upload_images(runtime, case_id, token, uploads)
    return success_response(request, ImageUploadSchema.model_validate(result))


@router.post(
    "/cases/{case_id}/evidence/text",
    status_code=201,
    response_model=ApiResponse[EvidenceSchema],
)
async def add_text_evidence_endpoint(
    request: Request,
    case_id: CaseId,
    payload: TextEvidenceRequest,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[EvidenceSchema]:
    evidence = await evidence_upload.add_text_evidence(runtime, case_id, token, payload.content)
    return success_response(request, EvidenceSchema.model_validate(evidence))


@router.get("/cases/{case_id}/evidence", response_model=ApiResponse[EvidenceListSchema])
async def list_evidence_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
    include: Literal["text_content"] | None = None,
) -> ApiResponse[EvidenceListSchema]:
    items = await evidence_read.list_evidence(
        runtime,
        case_id,
        token,
        include_text=include == "text_content",
    )
    return success_response(request, EvidenceListSchema.model_validate({"items": items}))


@router.get(
    "/cases/{case_id}/evidence/{evidence_id}/content",
    response_model=ApiResponse[EvidenceContentSchema],
)
async def read_evidence_content_endpoint(
    request: Request,
    case_id: CaseId,
    evidence_id: UUID,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[EvidenceContentSchema]:
    content = await evidence_read.read_evidence_content(runtime, case_id, token, evidence_id)
    return success_response(request, EvidenceContentSchema.model_validate(content))


@router.delete(
    "/cases/{case_id}/evidence/{evidence_id}",
    response_model=ApiResponse[DeletedSchema],
)
async def delete_evidence_endpoint(
    request: Request,
    case_id: CaseId,
    evidence_id: UUID,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[DeletedSchema]:
    await evidence_delete.delete_evidence(runtime, case_id, token, evidence_id)
    return success_response(request, DeletedSchema())


@router.post(
    "/cases/{case_id}/evidence/{evidence_id}/retry",
    response_model=ApiResponse[EvidenceSchema],
)
async def retry_evidence_endpoint(
    request: Request,
    case_id: CaseId,
    evidence_id: UUID,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[EvidenceSchema]:
    evidence = await processing.retry_evidence(runtime, case_id, token, evidence_id)
    return success_response(request, EvidenceSchema.model_validate(evidence))


@router.post("/cases/{case_id}/processing", response_model=ApiResponse[ProcessingSchema])
async def process_case_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
    idempotency: Annotated[IdempotencyContext, Depends(case_idempotency)],
) -> ApiResponse[ProcessingSchema]:
    result = await processing.process_case(runtime, case_id, token, idempotency)
    return success_response(request, ProcessingSchema.model_validate(result))


@router.get("/cases/{case_id}/review", response_model=ApiResponse[ReviewSchema])
async def read_review_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[ReviewSchema]:
    result = await review.read_review(runtime, case_id, token)
    return success_response(request, ReviewSchema.model_validate(result))


@router.patch("/cases/{case_id}/fields/{field_id}", response_model=ApiResponse[FieldSchema])
async def decide_field_endpoint(
    request: Request,
    response: Response,
    case_id: CaseId,
    field_id: UUID,
    payload: FieldDecisionRequest,
    token: Token,
    runtime: RuntimeDep,
    if_match: IfMatch = None,
) -> ApiResponse[FieldSchema]:
    field = await review.decide_field(
        runtime,
        case_id,
        token,
        field_id,
        if_match,
        payload.to_decision(),
    )
    response.headers["ETag"] = format_etag(field.version)
    return success_response(request, FieldSchema.model_validate(field))


@router.get(
    "/cases/{case_id}/follow-up-questions",
    response_model=ApiResponse[QuestionListSchema],
)
async def list_questions_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[QuestionListSchema]:
    items = await follow_ups.list_questions(runtime, case_id, token)
    return success_response(request, QuestionListSchema.model_validate({"items": items}))


@router.put(
    "/cases/{case_id}/follow-up-questions/{question_id}/answer",
    response_model=ApiResponse[QuestionSchema],
)
async def answer_question_endpoint(
    request: Request,
    case_id: CaseId,
    question_id: UUID,
    payload: AnswerRequest,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[QuestionSchema]:
    question = await follow_ups.answer_question(
        runtime,
        case_id,
        token,
        question_id,
        payload.answer.value,
    )
    return success_response(request, QuestionSchema.model_validate(question))


@router.put(
    "/cases/{case_id}/follow-up-questions/{question_id}/skip",
    response_model=ApiResponse[QuestionSchema],
)
async def skip_question_endpoint(
    request: Request,
    case_id: CaseId,
    question_id: UUID,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[QuestionSchema]:
    question = await follow_ups.skip_question(runtime, case_id, token, question_id)
    return success_response(request, QuestionSchema.model_validate(question))


@router.put("/cases/{case_id}/reporter", response_model=ApiResponse[ReporterSchema])
async def save_reporter_endpoint(
    request: Request,
    case_id: CaseId,
    payload: ReporterRequest,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[ReporterSchema]:
    saved = await reporter.save_reporter(runtime, case_id, token, payload.to_details())
    return success_response(request, ReporterSchema.model_validate(saved))


@router.post("/cases/{case_id}/confirm", response_model=ApiResponse[ConfirmSchema])
async def confirm_case_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[ConfirmSchema]:
    result = await confirm_case.confirm_case(runtime, case_id, token)
    return success_response(request, ConfirmSchema.model_validate(result))


@router.get("/cases/{case_id}/timeline", response_model=ApiResponse[TimelineSchema])
async def read_timeline_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[TimelineSchema]:
    result = await timeline.read_timeline(runtime, case_id, token)
    return success_response(request, TimelineSchema.model_validate(result))


@router.post(
    "/cases/{case_id}/transactions",
    status_code=201,
    response_model=ApiResponse[TransactionUpdateSchema],
    dependencies=[Depends(limit_public("casework:create-transaction"))],
)
async def create_transaction_endpoint(
    request: Request,
    response: Response,
    case_id: CaseId,
    payload: TransactionCreateRequest,
    token: Token,
    runtime: RuntimeDep,
    idempotency: Annotated[IdempotencyContext, Depends(case_idempotency)],
) -> ApiResponse[TransactionUpdateSchema]:
    result = await timeline.create_transaction(runtime, case_id, token, idempotency, payload.to_changes())
    response.headers["ETag"] = format_etag(result.transaction.version)
    return success_response(request, TransactionUpdateSchema.model_validate(result))


@router.patch(
    "/cases/{case_id}/transactions/{transaction_id}",
    response_model=ApiResponse[TransactionUpdateSchema],
)
async def update_transaction_endpoint(
    request: Request,
    response: Response,
    case_id: CaseId,
    transaction_id: UUID,
    payload: TransactionPatchRequest,
    token: Token,
    runtime: RuntimeDep,
    if_match: IfMatch = None,
) -> ApiResponse[TransactionUpdateSchema]:
    result = await timeline.update_transaction(
        runtime,
        case_id,
        token,
        transaction_id,
        if_match,
        payload.to_changes(),
    )
    response.headers["ETag"] = format_etag(result.transaction.version)
    return success_response(request, TransactionUpdateSchema.model_validate(result))


@router.get("/cases/{case_id}/action-items", response_model=ApiResponse[ActionItemListSchema])
async def list_action_items_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[ActionItemListSchema]:
    items = await action_items.list_action_items(runtime, case_id, token)
    return success_response(request, ActionItemListSchema.model_validate({"items": items}))


@router.patch(
    "/cases/{case_id}/action-items/{item_id}",
    response_model=ApiResponse[ActionItemSchema],
)
async def update_action_item_endpoint(
    request: Request,
    response: Response,
    case_id: CaseId,
    item_id: UUID,
    payload: ActionItemPatchRequest,
    token: Token,
    runtime: RuntimeDep,
    if_match: IfMatch = None,
) -> ApiResponse[ActionItemSchema]:
    item = await action_items.update_action_item(
        runtime,
        case_id,
        token,
        item_id,
        payload.to_status(),
        if_match,
    )
    response.headers["ETag"] = format_etag(item.version)
    return success_response(request, ActionItemSchema.model_validate(item))


@router.put(
    "/cases/{case_id}/narrative",
    response_model=ApiResponse[NarrativeSchema],
    dependencies=[Depends(limit_public("casework:narrative"))],
)
async def submit_narrative_endpoint(
    request: Request,
    case_id: CaseId,
    payload: NarrativeRequest,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[NarrativeSchema]:
    result = await narrative.submit_narrative(runtime, case_id, token, payload.content)
    return success_response(request, NarrativeSchema.model_validate(result))


@router.post(
    "/cases/{case_id}/documents",
    status_code=201,
    response_model=ApiResponse[DocumentListSchema],
)
async def create_documents_endpoint(
    request: Request,
    case_id: CaseId,
    payload: CreateDocumentsRequest,
    token: Token,
    runtime: RuntimeDep,
    idempotency: Annotated[IdempotencyContext, Depends(case_idempotency)],
) -> ApiResponse[DocumentListSchema]:
    result = await documents.create_documents(
        runtime,
        case_id,
        token,
        payload.document_types,
        idempotency,
    )
    return success_response(request, DocumentListSchema.model_validate(result))


@router.get("/cases/{case_id}/documents", response_model=ApiResponse[DocumentListSchema])
async def list_documents_endpoint(
    request: Request,
    case_id: CaseId,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[DocumentListSchema]:
    result = await documents.list_documents(runtime, case_id, token)
    return success_response(request, DocumentListSchema.model_validate(result))


@router.get(
    "/cases/{case_id}/documents/{document_id}/content",
    response_model=ApiResponse[DocumentAccessSchema],
)
async def read_document_content_endpoint(
    request: Request,
    case_id: CaseId,
    document_id: UUID,
    token: Token,
    runtime: RuntimeDep,
) -> ApiResponse[DocumentAccessSchema]:
    access = await documents.document_access(runtime, case_id, token, document_id)
    return success_response(request, DocumentAccessSchema.model_validate(access))
