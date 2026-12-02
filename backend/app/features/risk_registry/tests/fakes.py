import copy
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.core.exceptions import AppException, ErrorCode
from app.core.idempotency import (
    IdempotencyClaim,
    StoredResponse,
    hash_idempotency_scope,
    hash_request_payload,
)
from app.core.security import entity_fingerprint
from app.features.risk_registry.application.ports import (
    EntitySupport,
    Repositories,
    SupportReconciliation,
)
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.domain.records import (
    Appeal,
    AppealStatus,
    FlagStatus,
    RiskFlag,
    RiskLevel,
)

START = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.current = START

    def __call__(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


@dataclass
class State:
    flags: dict[UUID, RiskFlag] = field(default_factory=dict)
    appeals: dict[UUID, Appeal] = field(default_factory=dict)
    idempotency: dict[bytes, tuple[bytes, int, Any]] = field(default_factory=dict)


class MemoryStore:
    def __init__(self, clock: Clock) -> None:
        self.state = State()
        self.clock = clock
        self.commits = 0
        self.entity_locks: list[UUID] = []
        self.fail_flag_saves_after: int | None = None
        self.flag_saves = 0


class MemoryFlags:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, flag: RiskFlag) -> None:
        self.store.state.flags[flag.id] = flag

    async def get(self, flag_id: UUID, *, lock: bool) -> RiskFlag | None:
        return self.store.state.flags.get(flag_id)

    async def save(self, flag: RiskFlag) -> RiskFlag:
        self.store.flag_saves += 1
        limit = self.store.fail_flag_saves_after
        if limit is not None and self.store.flag_saves > limit:
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE)
        current = self.store.state.flags.get(flag.id)
        if current is None or current.version != flag.version:
            raise AppException(ErrorCode.STALE_RESOURCE)
        saved = replace(flag, version=flag.version + 1, updated_at=self.store.clock())
        self.store.state.flags[flag.id] = saved
        return saved

    async def lock_entity(self, entity_id: UUID) -> None:
        self.store.entity_locks.append(entity_id)

    async def active_for_entity(self, entity_id: UUID, now: datetime) -> RiskFlag | None:
        matches = [
            flag
            for flag in self.store.state.flags.values()
            if flag.entity_id == entity_id
            and (
                flag.status is FlagStatus.PENDING
                or (
                    flag.status is FlagStatus.APPROVED
                    and (flag.expires_at is None or flag.expires_at > now)
                )
            )
        ]
        return max(matches, key=lambda flag: (flag.created_at, flag.id), default=None)

    async def latest_public(self, entity_id: UUID, now: datetime) -> RiskFlag | None:
        matches = [
            flag
            for flag in self.store.state.flags.values()
            if flag.entity_id == entity_id
            and flag.status is FlagStatus.APPROVED
            and (flag.expires_at is None or flag.expires_at > now)
        ]
        return max(matches, key=lambda flag: (flag.approved_at, flag.id), default=None)

    async def approved_for_entities(self, entity_ids: Sequence[UUID]) -> list[RiskFlag]:
        wanted = set(entity_ids)
        return sorted(
            (
                flag
                for flag in self.store.state.flags.values()
                if flag.entity_id in wanted and flag.status is FlagStatus.APPROVED
            ),
            key=lambda flag: flag.id,
        )

    async def entity_ids_with_flags(self, entity_ids: Sequence[UUID]) -> set[UUID]:
        wanted = set(entity_ids)
        return {flag.entity_id for flag in self.store.state.flags.values() if flag.entity_id in wanted}

    async def list(
        self,
        status: FlagStatus | None,
        risk_level: RiskLevel | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[RiskFlag]:
        rows = [
            flag
            for flag in self.store.state.flags.values()
            if (status is None or flag.status is status)
            and (risk_level is None or flag.risk_level is risk_level)
            and (after is None or (flag.created_at, flag.id) < after)
        ]
        rows.sort(key=lambda flag: (flag.created_at, flag.id), reverse=True)
        return rows[:limit]


class MemoryAppeals:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def add(self, appeal: Appeal) -> None:
        self.store.state.appeals[appeal.id] = appeal

    async def get(self, appeal_id: UUID, *, lock: bool) -> Appeal | None:
        return self.store.state.appeals.get(appeal_id)

    async def save(self, appeal: Appeal) -> Appeal:
        current = self.store.state.appeals.get(appeal.id)
        if current is None or current.version != appeal.version:
            raise AppException(ErrorCode.STALE_RESOURCE)
        saved = replace(appeal, version=appeal.version + 1, updated_at=self.store.clock())
        self.store.state.appeals[appeal.id] = saved
        return saved

    async def list(
        self,
        status: AppealStatus | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[Appeal]:
        rows = [
            appeal
            for appeal in self.store.state.appeals.values()
            if (status is None or appeal.status is status)
            and (after is None or (appeal.created_at, appeal.id) > after)
        ]
        rows.sort(key=lambda appeal: (appeal.created_at, appeal.id))
        return rows[:limit]


class MemoryIdempotency:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    async def claim(
        self,
        *,
        principal: str,
        method: str,
        path: str,
        key: str,
        payload: Any,
    ) -> IdempotencyClaim:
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
        self.store.state.idempotency[claim.scope_hash] = (
            claim.request_hash,
            status_code,
            copy.deepcopy(body),
        )


class MemoryScope:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def __call__(self) -> AbstractAsyncContextManager[Repositories]:
        return self._open()

    @asynccontextmanager
    async def _open(self) -> AsyncIterator[Repositories]:
        saved = copy.deepcopy(self.store.state)
        try:
            yield Repositories(
                flags=MemoryFlags(self.store),
                appeals=MemoryAppeals(self.store),
                idempotency=MemoryIdempotency(self.store),
            )
        except BaseException:
            self.store.state = saved
            raise
        self.store.commits += 1


class FakeSupport:
    def __init__(self) -> None:
        self.accounts: dict[bytes, UUID] = {}
        self.counts: dict[UUID, tuple[int, int]] = {}
        self.lookups: list[bytes] = []
        self.fail: Exception | None = None

    def register_account(self, normalized: str, supporting: int = 3, recipients: int = 3) -> UUID:
        entity_id = uuid4()
        self.accounts[entity_fingerprint(normalized)] = entity_id
        self.counts[entity_id] = (supporting, recipients)
        return entity_id

    def set_support(self, entity_id: UUID, supporting: int, recipients: int | None = None) -> None:
        self.counts[entity_id] = (supporting, supporting if recipients is None else recipients)

    def drop_entity(self, entity_id: UUID) -> None:
        self.counts.pop(entity_id, None)

    def _support(self, entity_id: UUID) -> EntitySupport | None:
        counts = self.counts.get(entity_id)
        if counts is None or counts[0] <= 0:
            return None
        return EntitySupport(entity_id=entity_id, supporting_case_count=counts[0], recipient_case_count=counts[1])

    async def find_bank_account(self, fingerprint: bytes) -> EntitySupport | None:
        if self.fail is not None:
            raise self.fail
        self.lookups.append(fingerprint)
        entity_id = self.accounts.get(fingerprint)
        return None if entity_id is None else self._support(entity_id)

    async def entity_support(self, entity_id: UUID) -> EntitySupport | None:
        if self.fail is not None:
            raise self.fail
        return self._support(entity_id)

    async def reconcile(self, entity_ids: Sequence[UUID]) -> SupportReconciliation:
        supported = [item for entity_id in entity_ids if (item := self._support(entity_id)) is not None]
        unsupported = [entity_id for entity_id in entity_ids if self._support(entity_id) is None]
        return SupportReconciliation(supported=tuple(supported), unsupported_entity_ids=tuple(unsupported))


@dataclass
class World:
    store: MemoryStore
    support: FakeSupport
    clock: Clock
    runtime: Runtime


def build_world() -> World:
    clock = Clock()
    store = MemoryStore(clock)
    support = FakeSupport()
    runtime = Runtime(
        transaction=MemoryScope(store),
        support=support,
        fingerprint=entity_fingerprint,
        now=clock,
    )
    return World(store=store, support=support, clock=clock, runtime=runtime)
