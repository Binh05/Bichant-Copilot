import asyncio
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.casework.application.access import open_case, require_state
from app.features.casework.application.commands import ImageUpload
from app.features.casework.application.mapping import evidence_view
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.staging import staged_objects
from app.features.casework.application.views import EvidenceView, ImageUploadResult
from app.features.casework.domain.case_policy import UPLOAD_STATES, status_after_change
from app.features.casework.domain.errors import InvalidImage, InvalidValue
from app.features.casework.domain.field_schemas import clean_text
from app.features.casework.domain.images import (
    ImageInfo,
    inspect_image,
    sanitize_filename,
)
from app.features.casework.domain.records import Evidence
from app.features.casework.domain.states import (
    MAX_IMAGES_PER_CASE,
    MAX_TEXT_BYTES,
    EvidenceType,
    ProcessingStatus,
)

EVIDENCE_PREFIX = "evidence"
TEXT_MIME_TYPE = "text/plain; charset=utf-8"
_IMAGE_ERRORS = {
    "too_large": ErrorCode.FILE_TOO_LARGE,
    "pixel_limit": ErrorCode.FILE_TOO_LARGE,
    "unsupported": ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    "corrupt": ErrorCode.UNSUPPORTED_MEDIA_TYPE,
}


@dataclass(frozen=True, slots=True)
class PreparedImage:
    filename: str | None
    data: bytes
    info: ImageInfo


def _prepare(upload: ImageUpload) -> PreparedImage:
    try:
        filename = sanitize_filename(upload.filename)
    except InvalidValue as exc:
        raise AppException(
            ErrorCode.INVALID_REQUEST,
            details=[ErrorDetail(field="files", code=exc.reason, message="Tên file quá dài.")],
        ) from exc
    try:
        info = inspect_image(upload.data)
    except InvalidImage as exc:
        raise AppException(_IMAGE_ERRORS[exc.kind]) from exc
    return PreparedImage(filename=filename, data=upload.data, info=info)


def _count_images(evidence: Sequence[Evidence]) -> int:
    return sum(1 for item in evidence if item.evidence_type is EvidenceType.IMAGE)


async def upload_images(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    uploads: Sequence[ImageUpload],
) -> ImageUploadResult:
    if not uploads:
        raise AppException(
            ErrorCode.INVALID_REQUEST,
            details=[ErrorDetail(field="files", code=ErrorCode.INVALID_REQUEST.value, message="Cần ít nhất một ảnh.")],
        )
    async with staged_objects(runtime.storage) as staged, runtime.transaction() as repos:
        now = runtime.now()
        case = await open_case(repos, case_id, token, now)
        require_state(case, UPLOAD_STATES)
        prepared = [await asyncio.to_thread(_prepare, upload) for upload in uploads]
        existing = await repos.evidence.list(case.id)
        by_sha = {item.sha256: item for item in existing}
        new_items: dict[bytes, PreparedImage] = {}
        for item in prepared:
            if item.info.sha256 not in by_sha:
                new_items.setdefault(item.info.sha256, item)
        if _count_images(existing) + len(new_items) > MAX_IMAGES_PER_CASE:
            raise AppException(ErrorCode.IMAGE_LIMIT_REACHED)
        for sha, item in new_items.items():
            key = await staged.put(EVIDENCE_PREFIX, item.data, item.info.extension)
            evidence = Evidence(
                id=runtime.new_id(),
                case_id=case.id,
                evidence_type=EvidenceType.IMAGE,
                original_filename=item.filename,
                mime_type=item.info.mime_type,
                size_bytes=len(item.data),
                sha256=sha,
                storage_key=key,
                content_text=None,
                processing_status=ProcessingStatus.PENDING,
                error_code=None,
                created_at=now,
            )
            await repos.evidence.add(evidence)
            by_sha[sha] = evidence
        created_ids = {by_sha[sha].id for sha in new_items}
        created = [by_sha[sha] for sha in new_items]
        duplicates: dict[UUID, Evidence] = {}
        for item in prepared:
            known = by_sha[item.info.sha256]
            if known.id not in created_ids:
                duplicates.setdefault(known.id, known)
        if created:
            next_status = status_after_change(case.status)
            if next_status is not case.status:
                await repos.cases.save(replace(case, status=next_status, updated_at=now))
        total_images = _count_images(existing) + len(created)
        return ImageUploadResult(
            created=tuple(evidence_view(item) for item in created),
            duplicates=tuple(evidence_view(item) for item in duplicates.values()),
            remaining_image_slots=MAX_IMAGES_PER_CASE - total_images,
        )


def _text_content(content: str) -> str:
    try:
        text = clean_text(content, multiline=True)
    except InvalidValue as exc:
        raise AppException(ErrorCode.VALIDATION_ERROR) from exc
    if not text:
        raise AppException(
            ErrorCode.VALIDATION_ERROR,
            details=[ErrorDetail(field="content", code="TEXT_LENGTH_INVALID", message="Nội dung không được để trống.")],
        )
    if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise AppException(ErrorCode.REQUEST_TOO_LARGE)
    return text


async def add_text_evidence(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    content: str,
) -> EvidenceView:
    text = _text_content(content)
    encoded = text.encode("utf-8")
    async with runtime.transaction() as repos:
        now = runtime.now()
        case = await open_case(repos, case_id, token, now)
        require_state(case, UPLOAD_STATES)
        digest = hashlib.sha256(encoded).digest()
        for item in await repos.evidence.list(case.id):
            if item.sha256 == digest:
                return evidence_view(item)
        evidence = Evidence(
            id=runtime.new_id(),
            case_id=case.id,
            evidence_type=EvidenceType.TEXT,
            original_filename=None,
            mime_type=TEXT_MIME_TYPE,
            size_bytes=len(encoded),
            sha256=digest,
            storage_key=None,
            content_text=text,
            processing_status=ProcessingStatus.PENDING,
            error_code=None,
            created_at=now,
        )
        await repos.evidence.add(evidence)
        next_status = status_after_change(case.status)
        if next_status is not case.status:
            await repos.cases.save(replace(case, status=next_status, updated_at=now))
        return evidence_view(evidence)
