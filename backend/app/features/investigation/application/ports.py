from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.features.casework.api import (
    ConfirmedCaseCursor,
    ConfirmedCaseDto,
    ConfirmedCasePage,
    ConfirmedGraphDto,
    EntitySupportReconciliation,
)
from app.features.investigation.domain.brief import BriefCluster, BriefDraft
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


class CaseworkPort(Protocol):
    async def confirmed_page(self, limit: int, after: ConfirmedCaseCursor | None) -> ConfirmedCasePage: ...

    async def confirmed_case(self, case_id: UUID) -> ConfirmedCaseDto | None: ...

    async def confirmed_graph(self, case_id: UUID) -> ConfirmedGraphDto | None: ...
    async def confirmed_graph_for_entity(self, entity_id: UUID) -> ConfirmedGraphDto | None: ...

    async def entity_support(self, entity_ids: Sequence[UUID]) -> EntitySupportReconciliation: ...


class RiskRegistryPort(Protocol):
    async def list_flags(
        self,
        status: str | None,
        risk_level: str | None,
        limit: int,
        after: RiskFlagCursor | None,
    ) -> RiskFlagPage: ...

    async def create_flag(self, command: CreateRiskFlagCommand, idempotency: RequestIdempotency) -> RiskFlagDto: ...

    async def approve_flag(self, command: FlagDecisionCommand) -> RiskFlagDto: ...

    async def reject_flag(self, command: FlagDecisionCommand) -> RiskFlagDto: ...

    async def revoke_flag(self, command: FlagDecisionCommand) -> RiskFlagDto: ...

    async def list_appeals(
        self,
        status: str | None,
        limit: int,
        after: AppealCursor | None,
    ) -> AppealPage: ...

    async def resolve_appeal(self, command: AppealDecisionCommand) -> AppealResolutionDto: ...

    async def reject_appeal(self, command: AppealDecisionCommand) -> AppealDto: ...


class BriefDrafter(Protocol):
    async def draft(self, cluster: BriefCluster, now: datetime) -> BriefDraft: ...
