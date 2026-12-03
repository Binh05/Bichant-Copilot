from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.api import (
    ActionProgressDto,
    ConfirmedCaseCursor,
    ConfirmedCaseDto,
    ConfirmedCasePage,
    ConfirmedEntityDto,
    ConfirmedEntitySupportDto,
    ConfirmedGraphDto,
    ConfirmedTransactionDto,
    EntitySupportReconciliation,
    GraphCaseDto,
    GraphEdgeDto,
    GraphEntityDto,
)
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.infrastructure.agent_brief import LibraryBriefDrafter
from app.features.risk_registry.api import (
    AppealCursor,
    AppealDecisionCommand,
    AppealDto,
    AppealPage,
    AppealResolutionDto,
    CreateRiskFlagCommand,
    FlagDecisionCommand,
    RequestIdempotency,
    RiskFlagCursor,
    RiskFlagDto,
    RiskFlagPage,
)

START = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)
PAGE_LIMIT = 100
SCORE_VERSION = "hackathon-v1"


def uid(number: int) -> UUID:
    return UUID(int=number)


def no_model() -> None:
    return None


@dataclass
class CaseRecord:
    dto: ConfirmedCaseDto
    links: dict[UUID, set[str]] = field(default_factory=dict)


class FakeCasework:
    def __init__(self) -> None:
        self.cases: dict[UUID, CaseRecord] = {}
        self.entities: dict[UUID, tuple[str, str]] = {}
        self.fail: BaseException | None = None
        self.page_calls = 0
        self.graph_calls = 0

    def add_entity(self, number: int, masked_value: str, entity_type: str = "bank_account") -> UUID:
        entity_id = uid(10_000 + number)
        self.entities[entity_id] = (entity_type, masked_value)
        return entity_id

    def add_case(
        self,
        number: int,
        *,
        status: str = "ready",
        urgent_score: int = 0,
        incident_at: datetime | None = None,
        created_at: datetime | None = None,
        outgoing: int = 1_000_000,
        incoming: int = 0,
        links: dict[UUID, tuple[str, ...]] | None = None,
        incident_summary: str | None = None,
        score_version: str = SCORE_VERSION,
    ) -> UUID:
        case_id = uid(number)
        links = links or {}
        transactions = (
            ConfirmedTransactionDto(
                transaction_id=uid(20_000 + number * 10),
                direction="outgoing",
                amount_vnd=outgoing,
                occurred_at=START + timedelta(minutes=number),
                counterparty_entity_id=next(iter(links), None),
            ),
            ConfirmedTransactionDto(
                transaction_id=uid(20_000 + number * 10 + 1),
                direction="incoming",
                amount_vnd=incoming,
                occurred_at=START + timedelta(minutes=number + 1),
                counterparty_entity_id=None,
            ),
        )
        dto = ConfirmedCaseDto(
            case_id=case_id,
            status=status,
            incident_at=incident_at,
            created_at=created_at or START + timedelta(minutes=number),
            urgent_score=urgent_score,
            score_version=score_version,
            total_outgoing_vnd=outgoing,
            total_incoming_vnd=incoming,
            loss_vnd=max(outgoing - incoming, 0),
            transactions=transactions,
            entities=(),
            action_progress=ActionProgressDto(total=3, pending=1, done=1, skipped=1),
            incident_summary=incident_summary,
        )
        record = CaseRecord(dto=dto, links={entity: set(roles) for entity, roles in links.items()})
        self.cases[case_id] = record
        self._refresh(record)
        return case_id

    def _refresh(self, record: CaseRecord) -> None:
        entities = tuple(
            ConfirmedEntityDto(
                entity_id=entity_id,
                entity_type=self.entities[entity_id][0],
                masked_value=self.entities[entity_id][1],
                roles=tuple(sorted(roles)),
            )
            for entity_id, roles in record.links.items()
        )
        record.dto = replace(record.dto, entities=entities)

    def link(self, case_id: UUID, entity_id: UUID, role: str = "recipient") -> None:
        record = self.cases[case_id]
        record.links.setdefault(entity_id, set()).add(role)
        self._refresh(record)

    def set_loss(self, case_id: UUID, loss_vnd: int) -> None:
        record = self.cases[case_id]
        record.dto = replace(record.dto, loss_vnd=loss_vnd, total_outgoing_vnd=loss_vnd, total_incoming_vnd=0)

    def set_summary(self, case_id: UUID, incident_summary: str | None) -> None:
        record = self.cases[case_id]
        record.dto = replace(record.dto, incident_summary=incident_summary)

    def _raise_if_failing(self) -> None:
        if self.fail is not None:
            raise self.fail

    async def confirmed_page(self, limit: int, after: ConfirmedCaseCursor | None) -> ConfirmedCasePage:
        self._raise_if_failing()
        self.page_calls += 1
        ordered = sorted(
            (record.dto for record in self.cases.values()),
            key=lambda item: (item.created_at, item.case_id),
        )
        if after is not None:
            ordered = [item for item in ordered if (item.created_at, item.case_id) > (after.created_at, after.case_id)]
        window = ordered[: min(limit, PAGE_LIMIT)]
        has_more = len(ordered) > len(window)
        cursor = ConfirmedCaseCursor(window[-1].created_at, window[-1].case_id) if has_more else None
        return ConfirmedCasePage(items=tuple(window), next_cursor=cursor)

    async def confirmed_case(self, case_id: UUID) -> ConfirmedCaseDto | None:
        self._raise_if_failing()
        record = self.cases.get(case_id)
        return None if record is None else record.dto

    async def confirmed_graph(self, case_id: UUID) -> ConfirmedGraphDto | None:
        self._raise_if_failing()
        self.graph_calls += 1
        if case_id not in self.cases:
            return None
        case_ids = {case_id}
        entity_ids: set[UUID] = set()
        while True:
            new_entities = set().union(*(set(self.cases[current].links) for current in case_ids)) - entity_ids
            reachable = entity_ids | new_entities
            new_cases = {current for current, record in self.cases.items() if set(record.links) & reachable} - case_ids
            if not new_entities and not new_cases:
                break
            entity_ids |= new_entities
            case_ids |= new_cases
        edges = [
            GraphEdgeDto(case_id=current, entity_id=entity_id, role=role)
            for current in case_ids
            for entity_id, roles in self.cases[current].links.items()
            for role in roles
        ]
        support = self._support_counts()
        return ConfirmedGraphDto(
            anchor_case_id=case_id,
            cases=tuple(
                GraphCaseDto(
                    case_id=current,
                    incident_at=self.cases[current].dto.incident_at,
                    created_at=self.cases[current].dto.created_at,
                    loss_vnd=self.cases[current].dto.loss_vnd,
                )
                for current in sorted(case_ids, key=str, reverse=True)
            ),
            entities=tuple(
                GraphEntityDto(
                    entity_id=entity_id,
                    entity_type=self.entities[entity_id][0],
                    masked_value=self.entities[entity_id][1],
                    roles=tuple(sorted({edge.role for edge in edges if edge.entity_id == entity_id}, reverse=True)),
                    supporting_case_count=support[entity_id][0],
                    recipient_case_count=support[entity_id][1],
                )
                for entity_id in sorted(entity_ids, key=str, reverse=True)
            ),
            edges=tuple(reversed(edges)),
        )

    async def confirmed_graph_for_entity(self, entity_id: UUID) -> ConfirmedGraphDto | None:
        self._raise_if_failing()
        supporting = [record.dto for record in self.cases.values() if entity_id in record.links]
        if not supporting:
            return None
        anchor = min(supporting, key=lambda item: (item.created_at, item.case_id))
        return await self.confirmed_graph(anchor.case_id)

    def _support_counts(self) -> dict[UUID, tuple[int, int]]:
        cases: dict[UUID, set[UUID]] = defaultdict(set)
        recipients: dict[UUID, set[UUID]] = defaultdict(set)
        for case_id, record in self.cases.items():
            for entity_id, roles in record.links.items():
                cases[entity_id].add(case_id)
                if "recipient" in roles:
                    recipients[entity_id].add(case_id)
        return {entity_id: (len(ids), len(recipients[entity_id])) for entity_id, ids in cases.items()}

    async def entity_support(self, entity_ids: Sequence[UUID]) -> EntitySupportReconciliation:
        self._raise_if_failing()
        support = self._support_counts()
        supported = tuple(
            ConfirmedEntitySupportDto(
                entity_id=entity_id,
                entity_type=self.entities[entity_id][0],
                masked_value=self.entities[entity_id][1],
                supporting_case_count=support[entity_id][0],
                recipient_case_count=support[entity_id][1],
            )
            for entity_id in entity_ids
            if entity_id in support
        )
        return EntitySupportReconciliation(
            supported=supported,
            unsupported_entity_ids=tuple(entity_id for entity_id in entity_ids if entity_id not in support),
        )


class Clock:
    def __init__(self) -> None:
        self.current = START

    def __call__(self) -> datetime:
        return self.current


class FakeRegistry:
    def __init__(self, casework: FakeCasework, clock: Clock) -> None:
        self.casework = casework
        self.clock = clock
        self.flags: dict[UUID, RiskFlagDto] = {}
        self.appeals: dict[UUID, AppealDto] = {}
        self.create_commands: list[CreateRiskFlagCommand] = []
        self.create_idempotency: list[RequestIdempotency] = []
        self.decisions: list[FlagDecisionCommand | AppealDecisionCommand] = []
        self.idempotent: dict[str, tuple[tuple[object, ...], RiskFlagDto]] = {}
        self.list_calls: list[tuple[str | None, str | None, int]] = []
        self.fail: BaseException | None = None
        self._counter = 0

    def _next_id(self) -> UUID:
        self._counter += 1
        return uid(900_000 + self._counter)

    def _raise_if_failing(self) -> None:
        if self.fail is not None:
            raise self.fail

    def seed_flag(
        self,
        entity_id: UUID,
        *,
        status: str = "pending",
        version: int = 1,
        reason_codes: tuple[str, ...] = ("MULTIPLE_REPORTS",),
        age_minutes: int = 0,
    ) -> RiskFlagDto:
        now = self.clock() + timedelta(minutes=age_minutes)
        flag = RiskFlagDto(
            flag_id=self._next_id(),
            entity_id=entity_id,
            risk_level="high",
            reason_codes=reason_codes,
            supporting_case_count=2,
            status=status,
            approved_by="staff-demo" if status in {"approved", "revoked"} else None,
            approved_at=now if status in {"approved", "revoked"} else None,
            expires_at=None,
            review_note=None,
            reviewed_by=None,
            reviewed_at=None,
            created_at=now,
            updated_at=now,
            version=version,
            etag=f'"{version}"',
        )
        self.flags[flag.flag_id] = flag
        return flag

    def seed_appeal(
        self,
        flag_id: UUID,
        *,
        email: str = "owner@example.com",
        statement: str = "Tôi là chủ tài khoản và đề nghị xem xét lại cảnh báo.",
        status: str = "open",
        age_minutes: int = 0,
    ) -> AppealDto:
        now = self.clock() + timedelta(minutes=age_minutes)
        appeal = AppealDto(
            appeal_id=self._next_id(),
            risk_flag_id=flag_id,
            receipt=f"GV-APL-{self._counter:08d}",
            contact_email=email,
            statement=statement,
            status=status,
            resolution_note=None,
            created_at=now,
            updated_at=now,
            resolved_at=None,
            version=1,
            etag='"1"',
        )
        self.appeals[appeal.appeal_id] = appeal
        return appeal

    def _bump(self, flag: RiskFlagDto, **changes: object) -> RiskFlagDto:
        version = flag.version + 1
        updated = replace(flag, version=version, etag=f'"{version}"', updated_at=self.clock(), **changes)
        self.flags[flag.flag_id] = updated
        return updated

    def _open_flag(self, command: FlagDecisionCommand, required_status: str) -> RiskFlagDto:
        flag = self.flags.get(command.flag_id)
        if flag is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        if command.if_match != flag.etag:
            raise AppException(ErrorCode.STALE_RESOURCE)
        if flag.status != required_status:
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        return flag

    async def list_flags(
        self,
        status: str | None,
        risk_level: str | None,
        limit: int,
        after: RiskFlagCursor | None,
    ) -> RiskFlagPage:
        self._raise_if_failing()
        self.list_calls.append((status, risk_level, limit))
        if status is not None and status not in {"pending", "approved", "rejected", "revoked"}:
            raise AppException(ErrorCode.VALIDATION_ERROR)
        rows = sorted(
            (
                flag
                for flag in self.flags.values()
                if (status is None or flag.status == status) and (risk_level is None or flag.risk_level == risk_level)
            ),
            key=lambda flag: (flag.created_at, flag.flag_id),
        )
        if after is not None:
            rows = [flag for flag in rows if (flag.created_at, flag.flag_id) > (after.created_at, after.flag_id)]
        page = rows[:limit]
        cursor = RiskFlagCursor(page[-1].created_at, page[-1].flag_id) if len(rows) > limit else None
        return RiskFlagPage(items=tuple(page), next_cursor=cursor)

    async def create_flag(self, command: CreateRiskFlagCommand, idempotency: RequestIdempotency) -> RiskFlagDto:
        self._raise_if_failing()
        self.create_commands.append(command)
        self.create_idempotency.append(idempotency)
        fingerprint = (
            command.entity_id,
            command.risk_level,
            tuple(command.reason_codes),
            command.expires_at,
            command.component_version,
        )
        stored = self.idempotent.get(idempotency.key)
        if stored is not None:
            if stored[0] != fingerprint:
                raise AppException(ErrorCode.IDEMPOTENCY_KEY_REUSED)
            return stored[1]
        if command.component_version != command.current_component_version:
            raise AppException(ErrorCode.STALE_COMPONENT)
        if any(
            flag.entity_id == command.entity_id and flag.status in {"pending", "approved"}
            for flag in self.flags.values()
        ):
            raise AppException(ErrorCode.ACTIVE_RISK_FLAG_EXISTS)
        support = (await self.casework.entity_support([command.entity_id])).supported
        if not support:
            raise AppException(ErrorCode.VALIDATION_ERROR)
        flag = self.seed_flag(command.entity_id, reason_codes=tuple(command.reason_codes))
        flag = replace(
            flag,
            risk_level=command.risk_level,
            expires_at=command.expires_at,
            supporting_case_count=support[0].supporting_case_count,
        )
        self.flags[flag.flag_id] = flag
        self.idempotent[idempotency.key] = (fingerprint, flag)
        return flag

    async def approve_flag(self, command: FlagDecisionCommand) -> RiskFlagDto:
        self._raise_if_failing()
        self.decisions.append(command)
        flag = self._open_flag(command, "pending")
        support = (await self.casework.entity_support([flag.entity_id])).supported
        if not support:
            raise AppException(ErrorCode.VALIDATION_ERROR)
        return self._bump(
            flag,
            status="approved",
            approved_by=command.reviewer,
            approved_at=self.clock(),
            reviewed_by=command.reviewer,
            review_note=command.note,
            supporting_case_count=support[0].supporting_case_count,
        )

    async def reject_flag(self, command: FlagDecisionCommand) -> RiskFlagDto:
        self._raise_if_failing()
        self.decisions.append(command)
        flag = self._open_flag(command, "pending")
        return self._bump(flag, status="rejected", reviewed_by=command.reviewer, review_note=command.note)

    async def revoke_flag(self, command: FlagDecisionCommand) -> RiskFlagDto:
        self._raise_if_failing()
        self.decisions.append(command)
        flag = self._open_flag(command, "approved")
        return self._bump(flag, status="revoked", reviewed_by=command.reviewer, review_note=command.note)

    async def list_appeals(
        self,
        status: str | None,
        limit: int,
        after: AppealCursor | None,
    ) -> AppealPage:
        self._raise_if_failing()
        rows = sorted(
            (appeal for appeal in self.appeals.values() if status is None or appeal.status == status),
            key=lambda appeal: (appeal.created_at, appeal.appeal_id),
        )
        if after is not None:
            rows = [item for item in rows if (item.created_at, item.appeal_id) > (after.created_at, after.appeal_id)]
        page = rows[:limit]
        cursor = AppealCursor(page[-1].created_at, page[-1].appeal_id) if len(rows) > limit else None
        return AppealPage(items=tuple(page), next_cursor=cursor)

    def _open_appeal(self, command: AppealDecisionCommand) -> AppealDto:
        appeal = self.appeals.get(command.appeal_id)
        if appeal is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        if command.if_match != appeal.etag:
            raise AppException(ErrorCode.STALE_RESOURCE)
        if appeal.status != "open":
            raise AppException(ErrorCode.INVALID_CASE_STATE)
        return appeal

    def _close_appeal(self, appeal: AppealDto, status: str, note: str) -> AppealDto:
        version = appeal.version + 1
        closed = replace(
            appeal,
            status=status,
            resolution_note=note,
            resolved_at=self.clock(),
            updated_at=self.clock(),
            version=version,
            etag=f'"{version}"',
        )
        self.appeals[appeal.appeal_id] = closed
        return closed

    async def resolve_appeal(self, command: AppealDecisionCommand) -> AppealResolutionDto:
        self._raise_if_failing()
        self.decisions.append(command)
        appeal = self._open_appeal(command)
        closed = self._close_appeal(appeal, "resolved", command.resolution_note)
        flag = self.flags.get(appeal.risk_flag_id)
        if flag is not None and flag.status == "approved":
            flag = self._bump(flag, status="revoked", reviewed_by=command.reviewer, review_note=command.resolution_note)
        return AppealResolutionDto(appeal=closed, flag=flag)

    async def reject_appeal(self, command: AppealDecisionCommand) -> AppealDto:
        self._raise_if_failing()
        self.decisions.append(command)
        appeal = self._open_appeal(command)
        return self._close_appeal(appeal, "rejected", command.resolution_note)


@dataclass
class World:
    casework: FakeCasework
    registry: FakeRegistry
    clock: Clock
    runtime: Runtime


def build_world() -> World:
    clock = Clock()
    casework = FakeCasework()
    registry = FakeRegistry(casework, clock)
    return World(
        casework=casework,
        registry=registry,
        clock=clock,
        runtime=Runtime(
            casework=casework,
            registry=registry,
            drafter=LibraryBriefDrafter(client_factory=no_model),
            now=clock,
        ),
    )
