from dataclasses import dataclass, field
from typing import Any, Literal

from app.features.casework.domain.states import ReporterRole


@dataclass(frozen=True, slots=True)
class IdempotencyContext:
    key: str
    principal: str
    method: str
    path: str


@dataclass(frozen=True, slots=True)
class CreateCaseCommand:
    reporter_role: ReporterRole
    helper_info: dict[str, Any] | None
    consent_accepted: bool
    consent_version: str

    def payload(self) -> dict[str, Any]:
        return {
            "reporter_role": self.reporter_role.value,
            "helper_info": self.helper_info,
            "consent": {"accepted": self.consent_accepted, "version": self.consent_version},
        }


@dataclass(frozen=True, slots=True)
class ImageUpload:
    filename: str | None
    data: bytes


@dataclass(frozen=True, slots=True)
class FieldDecision:
    action: Literal["confirm", "reject"]
    has_value: bool = False
    value: Any = None


@dataclass(frozen=True, slots=True)
class TransactionChanges:
    values: dict[str, Any] = field(default_factory=dict)
