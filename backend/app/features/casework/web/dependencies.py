from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from app.core.db import get_db_session
from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency import require_idempotency_key
from app.core.rate_limit import client_identity, hash_identity
from app.core.security import hash_case_token, require_case_token
from app.features.casework.application.commands import IdempotencyContext, ImageUpload
from app.features.casework.application.composition import build_sql_runtime
from app.features.casework.application.ports import CaseDeletionObserver
from app.features.casework.application.read_case import ensure_case_access
from app.features.casework.application.runtime import Runtime
from app.features.casework.domain.states import MAX_IMAGE_BYTES, MAX_IMAGES_PER_CASE

MULTIPART_OVERHEAD_BYTES = 1024 * 1024
MAX_UPLOAD_REQUEST_BYTES = MAX_IMAGES_PER_CASE * MAX_IMAGE_BYTES + MULTIPART_OVERHEAD_BYTES
MAX_FORM_FILES = 50
MAX_FORM_FIELDS = 5
UPLOAD_FIELD = "files"


SessionDep = Annotated[AsyncSession, Depends(get_db_session)]
TokenDep = Annotated[str, Depends(require_case_token)]


async def get_runtime(session: SessionDep) -> Runtime:
    return build_sql_runtime(session)


async def ignore_case_deletion(affected_entity_ids: tuple[UUID, ...]) -> None:
    return None


def get_case_deletion_observer() -> CaseDeletionObserver:
    return ignore_case_deletion


def public_idempotency(request: Request) -> IdempotencyContext:
    return IdempotencyContext(
        key=require_idempotency_key(request),
        principal=hash_identity(client_identity(request)),
        method=request.method,
        path=request.url.path,
    )


def case_idempotency(
    request: Request,
    token: TokenDep,
) -> IdempotencyContext:
    return IdempotencyContext(
        key=require_idempotency_key(request),
        principal=hash_case_token(token).hex(),
        method=request.method,
        path=request.url.path,
    )


async def read_image_uploads(
    request: Request,
    case_id: UUID,
    token: TokenDep,
    runtime: Annotated[Runtime, Depends(get_runtime)],
) -> list[ImageUpload]:
    await ensure_case_access(runtime, case_id, token)
    declared = request.headers.get("content-length", "")
    if not declared.isdigit():
        raise AppException(ErrorCode.INVALID_REQUEST)
    if int(declared) > MAX_UPLOAD_REQUEST_BYTES:
        raise AppException(ErrorCode.REQUEST_TOO_LARGE)
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise AppException(ErrorCode.UNSUPPORTED_MEDIA_TYPE)
    uploads: list[ImageUpload] = []
    async with request.form(max_files=MAX_FORM_FILES, max_fields=MAX_FORM_FIELDS) as form:
        for item in form.getlist(UPLOAD_FIELD):
            if not isinstance(item, UploadFile):
                raise AppException(ErrorCode.INVALID_REQUEST)
            data = await item.read(MAX_IMAGE_BYTES + 1)
            if len(data) > MAX_IMAGE_BYTES:
                raise AppException(ErrorCode.FILE_TOO_LARGE)
            uploads.append(ImageUpload(filename=item.filename, data=data))
    return uploads
