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
    approve_risk_flag,
    create_risk_flag,
    list_appeals_for_review,
    list_risk_flags,
    reject_appeal_keep_flag,
    reject_risk_flag,
    resolve_appeal_and_revoke_flag,
    revoke_risk_flag,
)


class RiskRegistryGateway:
    async def list_flags(
        self,
        status: str | None,
        risk_level: str | None,
        limit: int,
        after: RiskFlagCursor | None,
    ) -> RiskFlagPage:
        return await list_risk_flags(status, risk_level, limit, after)

    async def create_flag(self, command: CreateRiskFlagCommand, idempotency: RequestIdempotency) -> RiskFlagDto:
        return await create_risk_flag(command, idempotency)

    async def approve_flag(self, command: FlagDecisionCommand) -> RiskFlagDto:
        return await approve_risk_flag(command)

    async def reject_flag(self, command: FlagDecisionCommand) -> RiskFlagDto:
        return await reject_risk_flag(command)

    async def revoke_flag(self, command: FlagDecisionCommand) -> RiskFlagDto:
        return await revoke_risk_flag(command)

    async def list_appeals(
        self,
        status: str | None,
        limit: int,
        after: AppealCursor | None,
    ) -> AppealPage:
        return await list_appeals_for_review(status, limit, after)

    async def resolve_appeal(self, command: AppealDecisionCommand) -> AppealResolutionDto:
        return await resolve_appeal_and_revoke_flag(command)

    async def reject_appeal(self, command: AppealDecisionCommand) -> AppealDto:
        return await reject_appeal_keep_flag(command)
