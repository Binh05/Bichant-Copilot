from collections.abc import Sequence
from uuid import UUID, uuid4

from sqlalchemy import delete, exists, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.records import CaseEntityLink, Entity, LinkedEntity
from app.features.casework.domain.states import EntityRole, EntityType, LinkSource
from app.features.casework.infrastructure.models.entities import (
    CaseEntityModel,
    EntityModel,
)


def to_entity(model: EntityModel) -> Entity:
    return Entity(
        id=model.id,
        entity_type=EntityType(model.entity_type),
        fingerprint=bytes(model.fingerprint),
        masked_value=model.masked_value,
    )


def to_link(model: CaseEntityModel) -> CaseEntityLink:
    return CaseEntityLink(
        case_id=model.case_id,
        entity_id=model.entity_id,
        role=EntityRole(model.role),
        source_type=LinkSource(model.source_type),
        first_seen_at=model.first_seen_at,
    )


class SqlEntityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert(
        self,
        entity_type: EntityType,
        fingerprint: bytes,
        masked_value: str,
    ) -> Entity:
        await self._session.execute(
            pg_insert(EntityModel)
            .values(
                id=uuid4(),
                entity_type=entity_type.value,
                fingerprint=fingerprint,
                masked_value=masked_value,
            )
            .on_conflict_do_nothing(index_elements=["entity_type", "fingerprint"])
        )
        statement = (
            select(EntityModel)
            .where(EntityModel.entity_type == entity_type.value, EntityModel.fingerprint == fingerprint)
            .execution_options(populate_existing=True)
        )
        return to_entity((await self._session.execute(statement)).scalar_one())

    async def by_ids(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]:
        if not entity_ids:
            return {}
        statement = (
            select(EntityModel)
            .where(EntityModel.id.in_(list(entity_ids)))
            .execution_options(populate_existing=True)
        )
        return {
            model.id: to_entity(model) for model in (await self._session.execute(statement)).scalars()
        }

    async def replace_links(self, case_id: UUID, links: Sequence[CaseEntityLink]) -> None:
        await self._session.execute(
            delete(CaseEntityModel)
            .where(CaseEntityModel.case_id == case_id)
            .execution_options(synchronize_session=False)
        )
        if links:
            await self._session.execute(
                insert(CaseEntityModel),
                [
                    {
                        "case_id": link.case_id,
                        "entity_id": link.entity_id,
                        "role": link.role.value,
                        "source_type": link.source_type.value,
                        "first_seen_at": link.first_seen_at,
                    }
                    for link in links
                ],
            )

    async def linked(self, case_id: UUID) -> list[LinkedEntity]:
        statement = (
            select(CaseEntityModel, EntityModel)
            .join(EntityModel, EntityModel.id == CaseEntityModel.entity_id)
            .where(CaseEntityModel.case_id == case_id)
            .order_by(EntityModel.entity_type, CaseEntityModel.role, EntityModel.id)
            .execution_options(populate_existing=True)
        )
        rows = (await self._session.execute(statement)).all()
        return [LinkedEntity(link=to_link(link), entity=to_entity(entity)) for link, entity in rows]

    async def linked_entity_ids(self, case_id: UUID) -> list[UUID]:
        statement = (
            select(CaseEntityModel.entity_id)
            .where(CaseEntityModel.case_id == case_id)
            .distinct()
        )
        return list((await self._session.execute(statement)).scalars())

    async def delete_orphans(self, entity_ids: Sequence[UUID]) -> list[UUID]:
        if not entity_ids:
            return []
        locked = await self._session.execute(
            select(EntityModel.id)
            .where(EntityModel.id.in_(list(entity_ids)))
            .order_by(EntityModel.id)
            .with_for_update()
        )
        candidates = list(locked.scalars())
        if not candidates:
            return []
        linked = exists().where(CaseEntityModel.entity_id == EntityModel.id)
        deleted = await self._session.execute(
            delete(EntityModel)
            .where(EntityModel.id.in_(candidates), ~linked)
            .returning(EntityModel.id)
            .execution_options(synchronize_session=False)
        )
        return sorted(deleted.scalars())