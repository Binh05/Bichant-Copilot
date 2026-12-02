from collections.abc import Sequence
from uuid import UUID

from app.features.risk_registry.application import (
    approve_flag,
    check_account,
    create_flag,
    list_appeals,
    list_flags,
    reconcile,
    reject_appeal,
    reject_flag,
    resolve_appeal,
    revoke_flag,
    submit_appeal,
)
from app.features.risk_registry.application.composition import standalone_runtime
from app.features.risk_registry.contracts import (
    AccountRiskCheckDto,
    AppealCursor,
    AppealDecisionCommand,
    AppealDto,
    AppealPage,
    AppealReceiptDto,
    AppealResolutionDto,
    CreateRiskFlagCommand,
    FlagDecisionCommand,
    RequestIdempotency,
    RiskFlagCursor,
    RiskFlagDto,
    RiskFlagPage,
    RiskReconciliationDto,
    SubmitAppealCommand,
)


async def check_recipient_account(account_number: str, bank_code: str) -> AccountRiskCheckDto:
    async with standalone_runtime() as runtime:
        return await check_account.check_account(runtime, account_number, bank_code)


async def submit_public_appeal(
    command: SubmitAppealCommand,
    idempotency: RequestIdempotency,
) -> AppealReceiptDto:
    async with standalone_runtime() as runtime:
        return await submit_appeal.submit_appeal(runtime, command, idempotency)


async def list_risk_flags(
    status: str | None = None,
    risk_level: str | None = None,
    limit: int = 25,
    after: RiskFlagCursor | None = None,
) -> RiskFlagPage:
    async with standalone_runtime() as runtime:
        return await list_flags.list_risk_flags(runtime, status, risk_level, limit, after)


async def create_risk_flag(
    command: CreateRiskFlagCommand,
    idempotency: RequestIdempotency,
) -> RiskFlagDto:
    async with standalone_runtime() as runtime:
        return await create_flag.create_risk_flag(runtime, command, idempotency)


async def approve_risk_flag(command: FlagDecisionCommand) -> RiskFlagDto:
    async with standalone_runtime() as runtime:
        return await approve_flag.approve_risk_flag(runtime, command)


async def reject_risk_flag(command: FlagDecisionCommand) -> RiskFlagDto:
    async with standalone_runtime() as runtime:
        return await reject_flag.reject_risk_flag(runtime, command)


async def revoke_risk_flag(command: FlagDecisionCommand) -> RiskFlagDto:
    async with standalone_runtime() as runtime:
        return await revoke_flag.revoke_risk_flag(runtime, command)


async def list_appeals_for_review(
    status: str | None = None,
    limit: int = 25,
    after: AppealCursor | None = None,
) -> AppealPage:
    async with standalone_runtime() as runtime:
        return await list_appeals.list_appeals(runtime, status, limit, after)


async def resolve_appeal_and_revoke_flag(command: AppealDecisionCommand) -> AppealResolutionDto:
    async with standalone_runtime() as runtime:
        return await resolve_appeal.resolve_appeal(runtime, command)


async def reject_appeal_keep_flag(command: AppealDecisionCommand) -> AppealDto:
    async with standalone_runtime() as runtime:
        return await reject_appeal.reject_appeal(runtime, command)


async def reconcile_deleted_entities(entity_ids: Sequence[UUID]) -> RiskReconciliationDto:
    async with standalone_runtime() as runtime:
        return await reconcile.reconcile_deleted_entities(runtime, entity_ids)
