from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.records import Case, Entity, Transaction
from app.features.casework.domain.states import EntityRole, EntityType
from app.features.casework.domain.support import SupportCriteria, SupportLink
from app.features.casework.infrastructure.models.cases import CaseModel
from app.features.casework.infrastructure.models.entities import (
    CaseEntityModel,
    EntityModel,
)
from app.features.casework.infrastructure.models.transactions import TransactionModel
from app.features.casework.infrastructure.repositories.cases import to_case
from app.features.casework.infrastructure.repositories.entities import to_entity
from app.features.casework.infrastructure.repositories.transactions import (
    to_transaction,
)


def supporting_links_statement(criteria: SupportCriteria) -> Select[tuple[UUID, UUID, str]]:
    return (
        select(CaseEntityModel.case_id, CaseEntityModel.entity_id, CaseEntityModel.role)
        .join(CaseModel, CaseModel.id == CaseEntityModel.case_id)
        .where(
            CaseModel.status.in_([status.value for status in criteria.case_statuses]),
            CaseModel.expires_at > criteria.now,
            CaseEntityModel.role.in_([role.value for role in criteria.roles]),
            CaseEntityModel.source_type.in_([source.value for source in criteria.sources]),
        )
        .order_by(CaseEntityModel.case_id, CaseEntityModel.entity_id, CaseEntityModel.role)
    )


class SqlGraphRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_entity(self, entity_type: EntityType, fingerprint: bytes) -> Entity | None:
        statement = (
            select(EntityModel)
            .where(EntityModel.entity_type == entity_type.value, EntityModel.fingerprint == fingerprint)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_entity(model)

    async def cases_by_ids(self, case_ids: Sequence[UUID]) -> list[Case]:
        if not case_ids:
            return []
        statement = (
            select(CaseModel)
            .where(CaseModel.id.in_(list(case_ids)))
            .order_by(CaseModel.created_at, CaseModel.id)
            .execution_options(populate_existing=True)
        )
        return [to_case(model) for model in (await self._session.execute(statement)).scalars()]

    async def links_for_entities(
        self,
        entity_ids: Sequence[UUID],
        criteria: SupportCriteria,
    ) -> list[SupportLink]:
        if not entity_ids:
            return []
        statement = supporting_links_statement(criteria).where(CaseEntityModel.entity_id.in_(list(entity_ids)))
        return await self._links(statement)

    async def links_for_cases(
        self,
        case_ids: Sequence[UUID],
        criteria: SupportCriteria,
    ) -> list[SupportLink]:
        if not case_ids:
            return []
        statement = supporting_links_statement(criteria).where(CaseEntityModel.case_id.in_(list(case_ids)))
        return await self._links(statement)

    async def confirmed_transactions(self, case_ids: Sequence[UUID]) -> list[Transaction]:
        if not case_ids:
            return []
        statement = (
            select(TransactionModel)
            .where(TransactionModel.case_id.in_(list(case_ids)), TransactionModel.is_confirmed.is_(True))
            .order_by(TransactionModel.case_id, TransactionModel.occurred_at, TransactionModel.id)
            .execution_options(populate_existing=True)
        )
        return [to_transaction(model) for model in (await self._session.execute(statement)).scalars()]

    async def _links(self, statement: Select[tuple[UUID, UUID, str]]) -> list[SupportLink]:
        rows = (await self._session.execute(statement)).all()
        return [SupportLink(case_id=case_id, entity_id=entity_id, role=EntityRole(role)) for case_id, entity_id, role in rows]
