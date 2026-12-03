from collections.abc import Callable
from typing import Annotated

from fastapi import Header, Request, Response

from app.core.config import StaffScope
from app.core.idempotency import require_idempotency_key
from app.core.security import require_staff
from app.features.investigation.application.composition import build_runtime
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import IdempotencyInput

ETAG_HEADER = "ETag"

console_reader = require_staff(StaffScope.CONSOLE_READ)
risk_reviewer = require_staff(StaffScope.RISK_REVIEW)
appeal_reviewer = require_staff(StaffScope.APPEAL_REVIEW)

IfMatchHeader = Annotated[str | None, Header(alias="If-Match", max_length=256)]


def get_runtime() -> Runtime:
    return build_runtime()


def flag_idempotency(request: Request) -> IdempotencyInput:
    return IdempotencyInput(
        key=require_idempotency_key(request),
        method=request.method,
        path=request.url.path,
    )


def etag_setter(response: Response) -> Callable[[str], None]:
    def apply(etag: str) -> None:
        response.headers[ETAG_HEADER] = etag

    return apply
