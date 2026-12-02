from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.investigation.application.mapping import to_component
from app.features.investigation.application.runtime import Runtime
from app.features.investigation.contracts import ComponentDto


async def read_component(runtime: Runtime, case_id: UUID) -> ComponentDto:
    graph = await runtime.casework.confirmed_graph(case_id)
    if graph is None:
        raise AppException(ErrorCode.CASE_NOT_FOUND)
    return to_component(graph, runtime.now())


async def read_entity_component(runtime: Runtime, entity_id: UUID) -> ComponentDto:
    graph = await runtime.casework.confirmed_graph_for_entity(entity_id)
    if graph is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    component = to_component(graph, runtime.now())
    if all(item.entity_id != entity_id for item in component.entities):
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    return component
