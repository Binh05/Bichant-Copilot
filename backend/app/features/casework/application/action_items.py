from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.access import (
    open_case,
    require_current_version,
    require_state,
)
from app.features.casework.application.mapping import action_item_view
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import ActionItemView
from app.features.casework.domain.case_policy import ACTION_STATES
from app.features.casework.domain.records import ActionItem
from app.features.casework.domain.states import ActionStatus


def ordered_views(items: Sequence[ActionItem], now: datetime) -> tuple[ActionItemView, ...]:
    ordered = sorted(
        items,
        key=lambda item: (-item.priority, item.due_at is None, item.due_at or now, str(item.id)),
    )
    return tuple(action_item_view(item) for item in ordered)


async def list_action_items(
    runtime: Runtime,
    case_id: UUID,
    token: str,
) -> tuple[ActionItemView, ...]:
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now(), lock=False)
        return ordered_views(await repos.action_items.list(case.id), runtime.now())


async def update_action_item(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    item_id: UUID,
    status: ActionStatus,
    if_match: str | None,
) -> ActionItemView:
    async with runtime.transaction() as repos:
        now = runtime.now()
        case = await open_case(repos, case_id, token, now)
        require_state(case, ACTION_STATES)
        item = await repos.action_items.get(case.id, item_id)
        if item is None:
            raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
        require_current_version(if_match, item.version)
        saved = await repos.action_items.save(
            replace(item, status=status, completed_at=now)
        )
        return action_item_view(saved)
