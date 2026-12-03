import unicodedata
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    model_validator,
)

VisionFieldKey = Literal[
    "victim.full_name",
    "victim.phone",
    "victim.address",
    "incident.summary",
    "incident.started_at",
    "transaction.amount_vnd",
    "transaction.direction",
    "transaction.occurred_at",
    "transaction.code",
    "recipient.account_number",
    "recipient.name",
    "contact.phone",
    "contact.url",
]

_KEPT_CONTROL_CHARACTERS = {"\n"}


def _strip_unsafe_characters(value: object) -> object:
    if not isinstance(value, str):
        return value
    return "".join(
        character
        for character in unicodedata.normalize("NFC", value)
        if character in _KEPT_CONTROL_CHARACTERS
        or unicodedata.category(character) not in {"Cc", "Cf", "Cs", "Co", "Cn"}
    )


def _text(max_length: int) -> Any:
    return Annotated[
        str,
        BeforeValidator(_strip_unsafe_characters),
        StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length),
    ]


ShortText = _text(200)
LongText = _text(2000)
CodeText = _text(100)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VisionAccount(_StrictModel):
    account_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=32)]
    bank_code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=20)] | None = None


class VisionField(_StrictModel):
    field_key: VisionFieldKey
    value: LongText | StrictInt | VisionAccount
    confidence: Annotated[float, Field(ge=0, le=1)]

    @model_validator(mode="after")
    def validate_value_matches_key(self) -> Self:
        if self.field_key == "transaction.amount_vnd" and type(self.value) is not int:
            raise ValueError("transaction.amount_vnd requires an integer")
        if self.field_key == "recipient.account_number" and not isinstance(self.value, VisionAccount):
            raise ValueError("recipient.account_number requires an account")
        if self.field_key not in {"transaction.amount_vnd", "recipient.account_number"} and not isinstance(
            self.value, str
        ):
            raise ValueError("text field requires a string")
        return self


class VisionTransaction(_StrictModel):
    direction: Literal["outgoing", "incoming"]
    amount_vnd: Annotated[StrictInt, Field(gt=0, le=10_000_000_000_000)]
    occurred_at: AwareDatetime | None = None
    transaction_code: CodeText | None = None
    bank_name: CodeText | None = None
    counterparty_name: ShortText | None = None
    counterparty_account: VisionAccount | None = None
    confidence: Annotated[float, Field(ge=0, le=1)]


class VisionExtraction(_StrictModel):
    fields: Annotated[list[VisionField], Field(max_length=60)]
    transactions: Annotated[list[VisionTransaction], Field(max_length=100)]


MAX_CASE_IMAGES = 10
MAX_CASE_TEXTS = 5
MAX_CASE_NOTES = 30

EvidenceKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
VisionNoteKind = Literal["claimed_receipt"]


@dataclass(frozen=True, slots=True)
class VisionImage:
    evidence_id: str
    data: bytes
    mime_type: str


@dataclass(frozen=True, slots=True)
class VisionText:
    evidence_id: str
    text: str


class VisionNote(_StrictModel):
    evidence_id: EvidenceKey
    kind: VisionNoteKind
    amount_vnd: Annotated[StrictInt, Field(gt=0, le=10_000_000_000_000)] | None = None


class VisionCaseReading(_StrictModel):
    items: Annotated[dict[EvidenceKey, VisionExtraction], Field(max_length=MAX_CASE_IMAGES + MAX_CASE_TEXTS)]
    notes: list[VisionNote] = Field(default_factory=list, max_length=MAX_CASE_NOTES)
    unreadable: list[EvidenceKey] = Field(default_factory=list, max_length=MAX_CASE_IMAGES)
    incomplete: list[EvidenceKey] = Field(default_factory=list, max_length=MAX_CASE_IMAGES + MAX_CASE_TEXTS)
