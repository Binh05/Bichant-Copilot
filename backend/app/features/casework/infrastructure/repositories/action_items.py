from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.action_plan import SourceRefValue
from app.features.casework.domain.records import ActionItem
from app.features.casework.domain.states import ActionStatus
from app.features.casework.infrastructure.models.action_items import ActionItemModel


def source_payload(source: SourceRefValue) -> dict[str, str]:
    return {
        "org": source.org,
        "label": source.label,
        "title": source.title,
        "url": source.url,
        "published": source.published,
    }


def source_value(payload: dict[str, Any]) -> SourceRefValue:
    return SourceRefValue(
        org=str(payload["org"]),
        label=str(payload.get("label", "")),
        title=str(payload["title"]),
        url=str(payload["url"]),
        published=str(payload.get("published", "")),
    )


def to_action_item(model: ActionItemModel) -> ActionItem:
    return ActionItem(
        id=model.id,
        case_id=model.case_id,
        rule_code=model.rule_code,
        title=model.title,
        instructions=model.instructions,
        priority=model.priority,
        due_at=model.due_at,
        status=ActionStatus(model.status),
        completed_at=model.completed_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        version=model.version,
        sources=tuple(source_value(payload) for payload in model.sources),
    )


class SqlActionItemRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, items: Sequence[ActionItem]) -> None:
        if not items:
            return
        await self._session.execute(
            insert(ActionItemModel),
            [
                {
                    "id": item.id,
                    "case_id": item.case_id,
                    "rule_code": item.rule_code,
                    "title": item.title,
                    "instructions": item.instructions,
                    "priority": item.priority,
                    "due_at": item.due_at,
                    "status": item.status.value,
                    "completed_at": item.completed_at,
                    "created_at": item.created_at,
                    "updated_at": item.updated_at,
                    "version": item.version,
                    "sources": [source_payload(source) for source in item.sources],
                }
                for item in items
            ],
        )

    async def list(self, case_id: UUID) -> list[ActionItem]:
        statement = (
            select(ActionItemModel)
            .where(ActionItemModel.case_id == case_id)
            .order_by(ActionItemModel.priority.desc(), ActionItemModel.due_at.asc().nulls_last(), ActionItemModel.id)
            .execution_options(populate_existing=True)
        )
        return [to_action_item(model) for model in (await self._session.execute(statement)).scalars()]

    async def get(self, case_id: UUID, item_id: UUID) -> ActionItem | None:
        statement = (
            select(ActionItemModel)
            .where(ActionItemModel.case_id == case_id, ActionItemModel.id == item_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_action_item(model)

    async def save(self, item: ActionItem) -> ActionItem:
        await self._session.execute(
            update(ActionItemModel)
            .where(ActionItemModel.id == item.id)
            .values(status=item.status.value, completed_at=item.completed_at)
            .execution_options(synchronize_session=False)
        )
        refreshed = await self.get(item.case_id, item.id)
        if refreshed is None:
            raise LookupError("action item disappeared during save")
        return refreshed

    async def delete_many(self, item_ids: Sequence[UUID]) -> None:
        if not item_ids:
            return
        await self._session.execute(
            delete(ActionItemModel)
            .where(ActionItemModel.id.in_(list(item_ids)))
            .execution_options(synchronize_session=False)
        )
