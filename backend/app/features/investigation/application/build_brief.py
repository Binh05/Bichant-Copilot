from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.investigation.application.read_component import read_component
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import BriefDto, BriefFactsDto
from app.features.investigation.domain.brief import (
    compute_facts,
    render_coordination_draft,
    render_summary,
)


async def build_brief(runtime: Runtime, case_id: UUID, component_version: str) -> BriefDto:
    component = await read_component(runtime, case_id)
    if component.component_version != component_version:
        raise AppException(ErrorCode.STALE_COMPONENT)
    facts = compute_facts(
        (item.loss_vnd for item in component.cases),
        (item.supporting_case_count for item in component.entities),
    )
    return BriefDto(
        component_version=component.component_version,
        facts=BriefFactsDto(
            case_count=facts.case_count,
            total_confirmed_loss_vnd=facts.total_confirmed_loss_vnd,
            common_entity_count=facts.common_entity_count,
        ),
        summary=render_summary(facts),
        coordination_draft=render_coordination_draft(facts),
        requires_staff_review=True,
    )
