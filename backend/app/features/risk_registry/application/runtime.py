from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.features.risk_registry.application.ports import (
    SupportGateway,
    TransactionScope,
)
from app.features.risk_registry.domain.appeal_policy import generate_receipt


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Runtime:
    transaction: TransactionScope
    support: SupportGateway
    fingerprint: Callable[[str], bytes]
    now: Callable[[], datetime] = utc_now
    new_id: Callable[[], UUID] = uuid4
    new_receipt: Callable[[], str] = generate_receipt
