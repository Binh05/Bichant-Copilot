"""Hợp đồng dữ liệu giữa agent (A), backend (B) và giao diện (C).

Quy ước:
- Tiền là số nguyên, đơn vị đồng. Không dùng float.
- Thời gian luôn có múi giờ.
- Giá trị đọc từ ảnh có ràng buộc định dạng chặt, để câu lệnh ẩn trong ảnh không lọt qua.
- `DisplayText` chỉ để hiển thị cho người dùng, không bao giờ được đưa vào prompt của agent.
"""

from datetime import timedelta, timezone
from enum import StrEnum
from typing import Annotated, Generic, Literal, TypeVar, Union

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints

VN_TZ = timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh")

MAX_QUESTIONS_PER_CASE = 3
MAX_IMAGES_PER_CASE = 10
MAX_IMAGE_BYTES = 5 * 1024 * 1024

# ---------------------------------------------------------------------------
# Kiểu có ràng buộc
# ---------------------------------------------------------------------------

AmountVnd = Annotated[int, Field(gt=0, le=100_000_000_000)]
AccountNumber = Annotated[str, StringConstraints(pattern=r"^\d{6,19}$")]
BankCode = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{2,15}$")]
TransactionRef = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{4,40}$")]
PersonName = Annotated[
    str, StringConstraints(max_length=64, pattern=r"^[^\W\d_]+(?: [^\W\d_]+){0,7}$")
]
# Số điện thoại, link, tên tài khoản mạng xã hội: không có khoảng trắng.
Token = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^\S+$")]
DisplayText = Annotated[str, StringConstraints(max_length=500)]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]

T = TypeVar("T")


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Extracted(BaseModel, Generic[T]):
    """Một giá trị đọc từ ảnh hoặc do người dùng nhập."""

    value: T | None = None
    confidence: Confidence = Confidence.LOW
    source_image_id: str | None = None  # None khi người dùng tự nhập
    confirmed: bool = False  # người dùng đã bấm xác nhận
    edited_by_user: bool = False


# ---------------------------------------------------------------------------
# Giao dịch và chứng cứ
# ---------------------------------------------------------------------------


class Direction(StrEnum):
    OUT = "out"  # nạn nhân chuyển đi
    IN = "in"  # nạn nhân nhận về


class Transaction(BaseModel):
    id: str
    direction: Extracted[Direction] = Field(default_factory=Extracted[Direction])
    amount_vnd: Extracted[AmountVnd] = Field(default_factory=Extracted[AmountVnd])
    occurred_at: Extracted[AwareDatetime] = Field(default_factory=Extracted[AwareDatetime])
    transaction_ref: Extracted[TransactionRef] = Field(default_factory=Extracted[TransactionRef])
    own_bank: Extracted[BankCode] = Field(default_factory=Extracted[BankCode])
    counterparty_account: Extracted[AccountNumber] = Field(default_factory=Extracted[AccountNumber])
    counterparty_bank: Extracted[BankCode] = Field(default_factory=Extracted[BankCode])
    counterparty_name: Extracted[PersonName] = Field(default_factory=Extracted[PersonName])
    memo: Extracted[DisplayText] = Field(default_factory=Extracted[DisplayText])  # chỉ hiển thị
    source_image_ids: list[str] = Field(default_factory=list)


EXTRACTED_TX_FIELDS: tuple[str, ...] = (
    "direction",
    "amount_vnd",
    "occurred_at",
    "transaction_ref",
    "own_bank",
    "counterparty_account",
    "counterparty_bank",
    "counterparty_name",
    "memo",
)


class EvidenceKind(StrEnum):
    IMAGE = "image"
    TEXT = "text"


class ReadStatus(StrEnum):
    PENDING = "pending"
    OK = "ok"
    FAILED = "failed"  # model lỗi: chuyển sang nhập tay
    NOT_RELEVANT = "not_relevant"  # ảnh không phải biên lai, sao kê hay tin nhắn


class DocType(StrEnum):
    TRANSFER_RECEIPT = "transfer_receipt"
    STATEMENT = "statement"
    CHAT = "chat"
    OTHER = "other"


class ContactKind(StrEnum):
    PHONE = "phone"
    ACCOUNT = "account"
    LINK = "link"
    HANDLE = "handle"


class Contact(BaseModel):
    """Dấu vết của kẻ lừa, dùng để nối các vụ trên đồ thị."""

    kind: ContactKind
    value: Extracted[Token]


class Evidence(BaseModel):
    id: str
    kind: EvidenceKind
    sha256: Sha256Hex
    mime: Literal["image/png", "image/jpeg", "text/plain"]
    size_bytes: int = Field(ge=0, le=MAX_IMAGE_BYTES)
    read_status: ReadStatus = ReadStatus.PENDING
    doc_type: DocType | None = None
    transaction_ids: list[str] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Chỗ thiếu, câu hỏi, kế hoạch
# ---------------------------------------------------------------------------


class GapKind(StrEnum):
    MISSING = "missing"
    LOW_CONFIDENCE = "low_confidence"
    CONFLICT = "conflict"  # cùng mã giao dịch nhưng khác số liệu
    POSSIBLE_DUPLICATE = "possible_duplicate"  # có thể bị tính tiền hai lần
    DUPLICATE_IMAGE = "duplicate_image"  # chỉ báo cho người dùng, không hỏi


class Gap(BaseModel):
    kind: GapKind
    code: str  # ổn định giữa các lần chạy, dùng để không hỏi lại
    severity: int = Field(ge=1, le=3)
    field: str | None = None
    transaction_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    askable: bool = True


class Question(BaseModel):
    id: str
    gap_code: str
    text: DisplayText
    reason: DisplayText
    allow_upload: bool = True
    asked_at: AwareDatetime
    answered: bool = False
    skipped: bool = False


class Situation(StrEnum):
    """Tình huống do code suy ra từ dữ liệu, dùng để chọn việc trong kế hoạch."""

    WITHIN_GOLDEN_WINDOW = "within_golden_window"  # ≤ 30 phút từ lần chuyển cuối
    RECEIVED_BAIT_MONEY = "received_bait_money"  # kẻ lừa trả "lãi" trước để tạo lòng tin
    MULTIPLE_BANKS = "multiple_banks"  # nạn nhân chuyển từ nhiều ngân hàng
    MULTIPLE_RECIPIENT_ACCOUNTS = "multiple_recipient_accounts"
    SECOND_SCAM_CONTACT = "second_scam_contact"  # vừa nhận tin lừa lần hai
    HELPER_MODE = "helper_mode"  # người thân làm hộ


class PlanItem(BaseModel):
    id: str  # ổn định giữa các lần lập lại kế hoạch, ví dụ "call_bank_hotline:VCB"
    code: str  # mã mẫu việc, ví dụ "call_bank_hotline"
    title: DisplayText
    detail: DisplayText = ""
    due_at: AwareDatetime | None = None
    priority: int = Field(ge=1, le=3)  # 1 là gấp nhất
    done: bool = False


# ---------------------------------------------------------------------------
# Trạng thái vụ việc
# ---------------------------------------------------------------------------


class Helper(BaseModel):
    """Người thân làm hộ (F-14)."""

    full_name: PersonName
    relationship: Annotated[str, StringConstraints(max_length=40)]


class CaseStatus(StrEnum):
    NEW = "new"
    READING = "reading"
    NEEDS_INPUT = "needs_input"
    NEEDS_REVIEW = "needs_review"
    READY = "ready"
    CLOSED = "closed"


class CaseState(BaseModel):
    case_id: str
    created_at: AwareDatetime
    consent_at: AwareDatetime  # F-09: phải đồng ý trước khi tải
    helper: Helper | None = None
    status: CaseStatus = CaseStatus.NEW
    evidence: list[Evidence] = Field(default_factory=list)
    transactions: list[Transaction] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    plan: list[PlanItem] = Field(default_factory=list)
    model_calls: int = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# Sự kiện vào agent và kết quả ra
# ---------------------------------------------------------------------------


class EvidenceUploaded(BaseModel):
    type: Literal["evidence_uploaded"] = "evidence_uploaded"
    evidence_ids: list[str]


class FieldsConfirmed(BaseModel):
    type: Literal["fields_confirmed"] = "fields_confirmed"
    transaction_ids: list[str]


class QuestionAnswered(BaseModel):
    """B đã cập nhật trường hoặc thêm ảnh trước khi gửi sự kiện này."""

    type: Literal["question_answered"] = "question_answered"
    question_id: str
    skipped: bool = False


class PlanItemToggled(BaseModel):
    type: Literal["plan_item_toggled"] = "plan_item_toggled"
    item_id: str
    done: bool


CaseEvent = Annotated[
    Union[EvidenceUploaded, FieldsConfirmed, QuestionAnswered, PlanItemToggled],
    Field(discriminator="type"),
]


class AgentEventKind(StrEnum):
    STEP = "step"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    QUESTION = "question"
    PLAN_UPDATE = "plan_update"
    WARNING = "warning"
    ERROR = "error"


class AgentEvent(BaseModel):
    """Một dòng trên màn hình "Đang xử lý"."""

    at: AwareDatetime
    kind: AgentEventKind
    message: DisplayText
    tool: str | None = None


class AgentResult(BaseModel):
    state: CaseState
    events: list[AgentEvent] = Field(default_factory=list)
    new_questions: list[Question] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Kết quả của các công cụ
# ---------------------------------------------------------------------------


class DamageSummary(BaseModel):
    total_out_vnd: int = Field(ge=0)
    total_in_vnd: int = Field(ge=0)
    net_loss_vnd: int = Field(ge=0)
    counted_transaction_ids: list[str]
    excluded_transaction_ids: list[str]  # thiếu dữ liệu hoặc chưa xác nhận
    out_by_counterparty_vnd: dict[str, int]


class TimelineEntry(BaseModel):
    transaction_id: str
    occurred_at: AwareDatetime
    direction: Direction
    amount_vnd: int
    counterparty_account: str | None
    running_net_out_vnd: int  # có thể âm: kẻ lừa thường trả "lãi" trước


class UrgencyFactor(BaseModel):
    code: str
    points: int
    detail: DisplayText


class UrgencyScore(BaseModel):
    score: int = Field(ge=0, le=100)
    factors: list[UrgencyFactor]


class ScamCategory(StrEnum):
    WITHDRAWAL_FEE = "withdrawal_fee"  # đòi nộp phí để rút tiền
    RECOVERY_SERVICE = "recovery_service"  # "dịch vụ thu hồi tiền"
    REFUND_OTHER_ACCOUNT = "refund_other_account"  # "chuyển nhầm", hoàn sang tài khoản khác


class RuleStrength(StrEnum):
    STRONG = "strong"
    WEAK = "weak"


class RuleHit(BaseModel):
    rule_id: str
    category: ScamCategory
    strength: RuleStrength
    start: int
    end: int
    matched_text: DisplayText  # văn bản của kẻ lừa: chỉ hiển thị


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ScamVerdict(BaseModel):
    risk: RiskLevel
    categories: list[ScamCategory]
    hits: list[RuleHit]
    source: Literal["rules", "rules+model"] = "rules"
