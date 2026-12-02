from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.features.investigation.application.ports import CaseworkPort, RiskRegistryPort


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Runtime:
    casework: CaseworkPort
    registry: RiskRegistryPort
    now: Callable[[], datetime] = utc_now
