from dataclasses import replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import insert, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, ErrorCode
from app.features.risk_registry.domain.records import Appeal, AppealStatus
from app.features.risk_registry.infrastructure.models.appeals import AppealModel


def to_appeal(model: AppealModel) -> Appeal:
    return Appeal(
        id=model.id,
        risk_flag_id=model.risk_flag_id,
        receipt=model.receipt,
        contact_email=model.contact_email,
        statement=model.statement,
        status=AppealStatus(model.status),
        resolution_note=model.resolution_note,
        created_at=model.created_at,
        updated_at=model.updated_at,
        resolved_at=model.resolved_at,
        version=model.version,
    )


class SqlAppealRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, appeal: Appeal) -> None:
        await self._session.execute(
            insert(AppealModel).values(
                id=appeal.id,
                risk_flag_id=appeal.risk_flag_id,
                receipt=appeal.receipt,
                contact_email=appeal.contact_email,
                statement=appeal.statement,
                status=appeal.status.value,
                resolution_note=appeal.resolution_note,
                created_at=appeal.created_at,
                updated_at=appeal.updated_at,
                resolved_at=appeal.resolved_at,
                version=appeal.version,
            )
        )

    async def get(self, appeal_id: UUID, *, lock: bool) -> Appeal | None:
        statement = (
            select(AppealModel)
            .where(AppealModel.id == appeal_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            statement = statement.with_for_update()
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_appeal(model)

    async def save(self, appeal: Appeal) -> Appeal:
        result = await self._session.execute(
            update(AppealModel)
            .where(AppealModel.id == appeal.id, AppealModel.version == appeal.version)
            .values(
                status=appeal.status.value,
                resolution_note=appeal.resolution_note,
                resolved_at=appeal.resolved_at,
            )
            .returning(AppealModel.version, AppealModel.updated_at)
            .execution_options(synchronize_session=False)
        )
        row = result.first()
        if row is None:
            raise AppException(ErrorCode.STALE_RESOURCE)
        return replace(appeal, version=row.version, updated_at=row.updated_at)

    async def list(
        self,
        status: AppealStatus | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[Appeal]:
        statement = select(AppealModel).execution_options(populate_existing=True)
        if status is not None:
            statement = statement.where(AppealModel.status == status.value)
        if after is not None:
            statement = statement.where(tuple_(AppealModel.created_at, AppealModel.id) > tuple_(after[0], after[1]))
        statement = statement.order_by(AppealModel.created_at, AppealModel.id).limit(limit)
        return [to_appeal(model) for model in (await self._session.execute(statement)).scalars()]
