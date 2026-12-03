from app.features.investigation.application.runtime import Runtime
from app.features.investigation.infrastructure.agent_brief import LibraryBriefDrafter
from app.features.investigation.infrastructure.casework_gateway import CaseworkGateway
from app.features.investigation.infrastructure.risk_registry_gateway import (
    RiskRegistryGateway,
)


def build_runtime() -> Runtime:
    return Runtime(casework=CaseworkGateway(), registry=RiskRegistryGateway(), drafter=LibraryBriefDrafter())
