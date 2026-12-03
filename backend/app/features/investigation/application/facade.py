from uuid import UUID

from app.features.investigation.application import read_component
from app.features.investigation.application.composition import build_runtime
from app.features.investigation.contracts import ComponentDto


async def read_case_component(case_id: UUID) -> ComponentDto:
    return await read_component.read_component(build_runtime(), case_id)
