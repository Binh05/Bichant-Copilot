from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PartnerScope
from app.core.db import get_db_session
from app.core.idempotency import require_idempotency_key
from app.core.rate_limit import (
    RateLimiter,
    client_identity,
    get_rate_limiter,
    hash_identity,
    partner_policy,
    public_policy,
)
from app.core.security import Principal, require_partner
from app.features.risk_registry.application.composition import build_sql_runtime
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.contracts import RequestIdempotency

PARTNER_CHECK_BUCKET = "risk-checks:accounts"
APPEAL_REFERENCE_BUCKET = "appeals:reference"

DbSession = Annotated[AsyncSession, Depends(get_db_session)]
PartnerPrincipal = Annotated[Principal, Depends(require_partner(PartnerScope.RISK_CHECK))]
Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]


async def get_runtime(session: DbSession) -> Runtime:
    return build_sql_runtime(session)


def partner_check_principal(principal: PartnerPrincipal, limiter: Limiter) -> Principal:
    limiter.consume(PARTNER_CHECK_BUCKET, principal.key_id, partner_policy())
    return principal


def limit_appeal_reference(limiter: RateLimiter, reference: str) -> None:
    limiter.consume(APPEAL_REFERENCE_BUCKET, reference, public_policy())


def appeal_idempotency(request: Request) -> RequestIdempotency:
    return RequestIdempotency(
        key=require_idempotency_key(request),
        principal=hash_identity(client_identity(request)),
        method=request.method,
        path=request.url.path,
    )
