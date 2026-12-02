from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from app.core.idempotency import IdempotencyClaim
from app.features.risk_registry.domain.records import (
    Appeal,
    AppealStatus,
    FlagStatus,
    RiskFlag,
    RiskLevel,
)


@dataclass(frozen=True, slots=True)
class EntitySupport:
    entity_id: UUID
    supporting_case_count: int
    recipient_case_count: int


@dataclass(frozen=True, slots=True)
class SupportReconciliation:
    supported: tuple[EntitySupport, ...]
    unsupported_entity_ids: tuple[UUID, ...]


class SupportGateway(Protocol):
    async def find_bank_account(self, fingerprint: bytes) -> EntitySupport | None: ...

    async def entity_support(self, entity_id: UUID) -> EntitySupport | None: ...

    async def reconcile(self, entity_ids: Sequence[UUID]) -> SupportReconciliation: ...


class FlagRepository(Protocol):
    async def add(self, flag: RiskFlag) -> None: ...

    async def get(self, flag_id: UUID, *, lock: bool) -> RiskFlag | None: ...

    async def save(self, flag: RiskFlag) -> RiskFlag: ...

    async def lock_entity(self, entity_id: UUID) -> None: ...

    async def active_for_entity(self, entity_id: UUID, now: datetime) -> RiskFlag | None: ...

    async def latest_public(self, entity_id: UUID, now: datetime) -> RiskFlag | None: ...

    async def list(
        self,
        status: FlagStatus | None,
        risk_level: RiskLevel | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[RiskFlag]: ...

    async def approved_for_entities(self, entity_ids: Sequence[UUID]) -> list[RiskFlag]: ...

    async def entity_ids_with_flags(self, entity_ids: Sequence[UUID]) -> set[UUID]: ...


class AppealRepository(Protocol):
    async def add(self, appeal: Appeal) -> None: ...

    async def get(self, appeal_id: UUID, *, lock: bool) -> Appeal | None: ...

    async def save(self, appeal: Appeal) -> Appeal: ...

    async def list(
        self,
        status: AppealStatus | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[Appeal]: ...


class IdempotencyStore(Protocol):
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
    flags: FlagRepository
    appeals: AppealRepository
    idempotency: IdempotencyStore


class TransactionScope(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[Repositories]: ...
