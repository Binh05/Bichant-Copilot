from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, insert, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.records import Case, StoredCase
from app.features.casework.domain.states import CaseStatus, ReporterRole
from app.features.casework.infrastructure.models.cases import CaseModel


def to_case(model: CaseModel) -> Case:
    return Case(
        id=model.id,
        status=CaseStatus(model.status),
        reporter_role=ReporterRole(model.reporter_role),
        helper_info=model.helper_info,
        incident_summary=model.incident_summary,
        incident_at=model.incident_at,
        urgent_score=model.urgent_score,
        consent_version=model.consent_version,
        consented_at=model.consented_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        expires_at=model.expires_at,
    )


class SqlCaseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, case: Case, token_hash: bytes) -> None:
        await self._session.execute(
            insert(CaseModel).values(
                id=case.id,
                access_token_hash=token_hash,
                status=case.status.value,
                reporter_role=case.reporter_role.value,
                helper_info=case.helper_info,
                incident_summary=case.incident_summary,
                incident_at=case.incident_at,
                urgent_score=case.urgent_score,
                consent_version=case.consent_version,
                consented_at=case.consented_at,
                created_at=case.created_at,
                updated_at=case.updated_at,
                expires_at=case.expires_at,
            )
        )

    async def load(self, case_id: UUID, *, lock: bool) -> StoredCase | None:
        statement = (
            select(CaseModel)
            .where(CaseModel.id == case_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            statement = statement.with_for_update()
        model = (await self._session.execute(statement)).scalar_one_or_none()
        if model is None:
            return None
        return StoredCase(case=to_case(model), token_hash=bytes(model.access_token_hash))

    async def save(self, case: Case) -> None:
        await self._session.execute(
            update(CaseModel)
            .where(CaseModel.id == case.id)
            .values(
                status=case.status.value,
                incident_summary=case.incident_summary,
                incident_at=case.incident_at,
                urgent_score=case.urgent_score,
                updated_at=case.updated_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def delete(self, case_id: UUID) -> None:
        await self._session.execute(
            delete(CaseModel)
            .where(CaseModel.id == case_id)
            .execution_options(synchronize_session=False)
        )

    async def expired_page(
        self,
        now: datetime,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[tuple[datetime, UUID]]:
        statement = select(CaseModel.expires_at, CaseModel.id).where(CaseModel.expires_at <= now)
        if after is not None:
            statement = statement.where(tuple_(CaseModel.expires_at, CaseModel.id) > tuple_(*after))
        statement = statement.order_by(CaseModel.expires_at, CaseModel.id).limit(limit)
        return [(row[0], row[1]) for row in (await self._session.execute(statement)).all()]
    async def list_by_status(
        self,
        statuses: Sequence[CaseStatus],
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[Case]:
        statement = select(CaseModel).where(CaseModel.status.in_([item.value for item in statuses]))
        if after is not None:
            statement = statement.where(tuple_(CaseModel.created_at, CaseModel.id) > tuple_(*after))
        statement = (
            statement.order_by(CaseModel.created_at, CaseModel.id)
            .limit(limit)
            .execution_options(populate_existing=True)
        )
        return [to_case(model) for model in (await self._session.execute(statement)).scalars()]
