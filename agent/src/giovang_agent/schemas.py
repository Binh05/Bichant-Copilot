"""Hợp đồng dữ liệu giữa agent (A), backend (B) và giao diện (C).

Quy ước:
- Tiền là số nguyên, đơn vị đồng. Không dùng float.
- Thời gian luôn có múi giờ.
- Giá trị đọc từ ảnh có ràng buộc định dạng. Ràng buộc chỉ là lớp phòng thủ đầu tiên:
  lớp chính là agent không bao giờ nhìn thấy chuỗi đọc từ ảnh (xem `design.md` mục 5).
- `DisplayText`, `PersonName`, `TransactionRef`, liên hệ: chỉ để hiển thị và đối chiếu,
  không bao giờ được đưa vào prompt của agent.
- Id (giao dịch, chứng cứ) do backend sinh, không lấy từ dữ liệu đọc được.
"""

import re
from datetime import timedelta, timezone
from enum import StrEnum
from typing import Annotated, Generic, Literal, TypeVar, Union

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

VN_TZ = timezone(timedelta(hours=7), name="Asia/Ho_Chi_Minh")

MAX_QUESTIONS_PER_CASE = 3
MAX_IMAGES_PER_CASE = 10
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_READER_ITEMS = 30  # số giao dịch, số liên hệ tối đa đọc từ một ảnh

# ---------------------------------------------------------------------------
# Kiểu có ràng buộc
# ---------------------------------------------------------------------------

EntityId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
AmountVnd = Annotated[int, Field(gt=0, le=100_000_000_000)]
AccountNumber = Annotated[str, StringConstraints(pattern=r"^\d{6,19}$")]
TransactionRef = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{4,40}$")]
PersonName = Annotated[
    str, StringConstraints(max_length=64, pattern=r"^[^\W\d_]+(?: [^\W\d_]+){0,7}$")
]
Token = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^\S+$")]
DisplayText = Annotated[str, StringConstraints(max_length=500)]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]

T = TypeVar("T")


class Bank(StrEnum):
    """Danh sách cố định. Bộ đọc không nhận ra thì để trống, người dùng chọn trong danh sách."""

    VCB = "VCB"
    BIDV = "BIDV"
    CTG = "CTG"  # VietinBank
    AGRIBANK = "AGRIBANK"
    TCB = "TCB"
    MBB = "MBB"
    ACB = "ACB"
    VPB = "VPB"
    TPB = "TPB"
    STB = "STB"  # Sacombank
    HDB = "HDB"
    VIB = "VIB"
    SHB = "SHB"
    EIB = "EIB"  # Eximbank
    MSB = "MSB"
    OCB = "OCB"
    SCB = "SCB"
    SEAB = "SEAB"
    LPB = "LPB"
    NAB = "NAB"
    ABB = "ABB"
    BAB = "BAB"
    VAB = "VAB"
    KLB = "KLB"
    NCB = "NCB"
    PGB = "PGB"
    SGB = "SGB"
    BVB = "BVB"
    CAKE = "CAKE"
    TIMO = "TIMO"
    MOMO = "MOMO"
    ZALOPAY = "ZALOPAY"
    VNPAY = "VNPAY"
    VIETTELMONEY = "VIETTELMONEY"
    SHOPEEPAY = "SHOPEEPAY"
    OTHER = "OTHER"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Extracted(BaseModel, Generic[T]):
    """Một giá trị trong hồ sơ: đọc từ ảnh hoặc do người dùng nhập.

    `confirmed` và `edited_by_user` chỉ do backend đặt khi người dùng thao tác.
    Đầu ra của bộ đọc dùng `ReaderField`, không có hai cờ này.
    """

    value: T | None = None
    confidence: Confidence = Confidence.LOW
    source_image_id: EntityId | None = None  # None khi người dùng tự nhập
    confirmed: bool = False
    edited_by_user: bool = False


class ReaderField(BaseModel, Generic[T]):
    """Một giá trị do bộ đọc trả về. Không có cờ xác nhận để ảnh không tự xác nhận được."""

    value: T | None = None
    confidence: Confidence = Confidence.LOW


# ---------------------------------------------------------------------------
# Giao dịch
# ---------------------------------------------------------------------------


class Direction(StrEnum):
    OUT = "out"  # nạn nhân chuyển đi
    IN = "in"  # nạn nhân nhận về


class Transaction(BaseModel):
    id: EntityId
    direction: Extracted[Direction] = Field(default_factory=Extracted[Direction])
    amount_vnd: Extracted[AmountVnd] = Field(default_factory=Extracted[AmountVnd])
    occurred_at: Extracted[AwareDatetime] = Field(default_factory=Extracted[AwareDatetime])
    transaction_ref: Extracted[TransactionRef] = Field(default_factory=Extracted[TransactionRef])
    own_bank: Extracted[Bank] = Field(default_factory=Extracted[Bank])
    counterparty_account: Extracted[AccountNumber] = Field(default_factory=Extracted[AccountNumber])
    counterparty_bank: Extracted[Bank] = Field(default_factory=Extracted[Bank])
    counterparty_name: Extracted[PersonName] = Field(default_factory=Extracted[PersonName])  # chỉ hiển thị
    memo: Extracted[DisplayText] = Field(default_factory=Extracted[DisplayText])  # chỉ hiển thị
    # Người dùng xác nhận giao dịch này thuộc vụ lừa. Bộ đọc không đặt được.
    # Sao kê thường có dòng không liên quan (lương, tiền điện): chỉ dòng `related` mới được tính.
    related: Extracted[bool] = Field(default_factory=Extracted[bool])
    # Người dùng xác nhận đây là bản trùng của giao dịch khác (cùng một lần chuyển trên hai ảnh).
    duplicate_of: EntityId | None = None
    # Người dùng xác nhận đây là giao dịch khác hẳn các giao dịch này (dù cùng số tiền).
    not_duplicate_of: list[EntityId] = Field(default_factory=list)
    # Code đặt khi gộp các bản ghi cùng mã giao dịch mà số liệu khác nhau.
    conflicting_fields: list[str] = Field(default_factory=list)
    source_image_ids: list[EntityId] = Field(default_factory=list)


# Các trường có dạng `Extracted`, dùng khi gộp bản ghi.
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
    "related",
)

# Các trường bộ đọc được phép trả về.
READER_TX_FIELDS: tuple[str, ...] = tuple(f for f in EXTRACTED_TX_FIELDS if f != "related")


class ReaderTransaction(BaseModel):
    direction: ReaderField[Direction] = Field(default_factory=ReaderField[Direction])
    amount_vnd: ReaderField[AmountVnd] = Field(default_factory=ReaderField[AmountVnd])
    occurred_at: ReaderField[AwareDatetime] = Field(default_factory=ReaderField[AwareDatetime])
    transaction_ref: ReaderField[TransactionRef] = Field(default_factory=ReaderField[TransactionRef])
    own_bank: ReaderField[Bank] = Field(default_factory=ReaderField[Bank])
    counterparty_account: ReaderField[AccountNumber] = Field(default_factory=ReaderField[AccountNumber])
    counterparty_bank: ReaderField[Bank] = Field(default_factory=ReaderField[Bank])
    counterparty_name: ReaderField[PersonName] = Field(default_factory=ReaderField[PersonName])
    memo: ReaderField[DisplayText] = Field(default_factory=ReaderField[DisplayText])


# ---------------------------------------------------------------------------
# Chứng cứ và liên hệ
# ---------------------------------------------------------------------------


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


CONTACT_PATTERNS: dict[ContactKind, re.Pattern[str]] = {
    ContactKind.PHONE: re.compile(r"(?:\+84|0)\d{9,10}"),
    ContactKind.ACCOUNT: re.compile(r"\d{6,19}"),
    ContactKind.LINK: re.compile(
        r"(?:https?://)?(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?::\d{2,5})?(?:/[A-Za-z0-9._~%/?#=&+:-]*)?"
    ),
    ContactKind.HANDLE: re.compile(r"@?[A-Za-z0-9._]{2,50}"),
}


def _check_contact_value(kind: ContactKind, value: str | None) -> None:
    if value is not None and not CONTACT_PATTERNS[kind].fullmatch(value):
        raise ValueError(f"giá trị liên hệ không đúng định dạng {kind}")


class Contact(BaseModel):
    """Dấu vết của kẻ lừa, dùng để nối các vụ trên đồ thị. Không vào prompt của agent."""

    kind: ContactKind
    value: Extracted[Token]

    @model_validator(mode="after")
    def _value_matches_kind(self) -> "Contact":
        _check_contact_value(self.kind, self.value.value)
        return self


class ReaderContact(BaseModel):
    kind: ContactKind
    value: ReaderField[Token]

    @model_validator(mode="after")
    def _value_matches_kind(self) -> "ReaderContact":
        _check_contact_value(self.kind, self.value.value)
        return self


class ReaderOutput(BaseModel):
    """Toàn bộ những gì bộ đọc ảnh được phép trả về. Dùng làm schema ép JSON cho model."""

    doc_type: DocType = DocType.OTHER
    readable: bool = False  # False: ảnh mờ hoặc không phải chứng cứ giao dịch
    transactions: list[ReaderTransaction] = Field(default_factory=list, max_length=MAX_READER_ITEMS)
    contacts: list[ReaderContact] = Field(default_factory=list, max_length=MAX_READER_ITEMS)


class Evidence(BaseModel):
    id: EntityId
    kind: EvidenceKind
    sha256: Sha256Hex
    mime: Literal["image/png", "image/jpeg", "text/plain"]
    size_bytes: int = Field(ge=0, le=MAX_IMAGE_BYTES)
    read_status: ReadStatus = ReadStatus.PENDING
    doc_type: DocType | None = None
    transaction_ids: list[EntityId] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Lời kể của nạn nhân
# ---------------------------------------------------------------------------


class TriState(StrEnum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class ScamType(StrEnum):
    TASK = "task"  # "làm nhiệm vụ", "cộng tác viên"
    INVESTMENT = "investment"
    IMPERSONATION_AUTHORITY = "impersonation_authority"  # giả công an, viện kiểm sát, tòa án
    IMPERSONATION_BANK = "impersonation_bank"  # giả nhân viên ngân hàng, ví, nhà mạng
    MISTAKEN_TRANSFER = "mistaken_transfer"
    LOAN = "loan"
    ROMANCE = "romance"
    SHOPPING = "shopping"
    JOB = "job"
    PRIZE = "prize"
    OTHER = "other"
    UNKNOWN = "unknown"


class ContactChannel(StrEnum):
    ZALO = "zalo"
    TELEGRAM = "telegram"
    FACEBOOK = "facebook"
    PHONE_CALL = "phone_call"
    SMS = "sms"
    WEBSITE_APP = "website_app"
    OTHER = "other"
    UNKNOWN = "unknown"


class NarrativeFacts(BaseModel):
    """Kết quả phân tích lời kể của nạn nhân.

    Bộ phân tích là một lời gọi model không có công cụ, chỉ được trả về khối này.
    Toàn bộ là enum: lời kể (có thể chứa tin nhắn của kẻ lừa) không đi tiếp vào agent.
    """

    scam_type: ScamType = ScamType.UNKNOWN
    channel: ContactChannel = ContactChannel.UNKNOWN
    shared_otp_or_password: TriState = TriState.UNKNOWN
    shared_card_details: TriState = TriState.UNKNOWN
    installed_unknown_app: TriState = TriState.UNKNOWN
    still_in_contact: TriState = TriState.UNKNOWN
    confidence: Confidence = Confidence.LOW


# ---------------------------------------------------------------------------
# Chỗ thiếu, câu hỏi, kế hoạch
# ---------------------------------------------------------------------------


class GapKind(StrEnum):
    MISSING = "missing"
    LOW_CONFIDENCE = "low_confidence"
    CONFLICT = "conflict"  # các ảnh cùng mã giao dịch nhưng khác số liệu
    POSSIBLE_DUPLICATE = "possible_duplicate"  # có thể cùng một giao dịch trên nhiều ảnh
    IMPLAUSIBLE = "implausible"  # ví dụ giờ giao dịch ở tương lai
    DUPLICATE_IMAGE = "duplicate_image"  # chỉ báo cho người dùng, không hỏi


class Gap(BaseModel):
    kind: GapKind
    # Ổn định giữa các lần chạy, dùng để không hỏi lại. Chỉ chứa id và tên trường do code sinh.
    code: str
    severity: int = Field(ge=1, le=3)
    field: str | None = None
    transaction_ids: list[EntityId] = Field(default_factory=list)
    evidence_ids: list[EntityId] = Field(default_factory=list)
    askable: bool = True


class Question(BaseModel):
    id: EntityId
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
    RECEIVED_BAIT_MONEY = "received_bait_money"  # kẻ lừa trả "lãi" trước khi nạn nhân chuyển tiếp
    MULTIPLE_BANKS = "multiple_banks"  # nạn nhân chuyển từ nhiều ngân hàng
    MULTIPLE_RECIPIENT_ACCOUNTS = "multiple_recipient_accounts"
    SECOND_SCAM_CONTACT = "second_scam_contact"  # vừa nhận tin lừa lần hai
    HELPER_MODE = "helper_mode"  # người thân làm hộ
    CREDENTIALS_SHARED = "credentials_shared"  # đã đọc OTP, mật khẩu hoặc thông tin thẻ
    REMOTE_APP_INSTALLED = "remote_app_installed"  # đã cài ứng dụng lạ theo hướng dẫn
    STILL_IN_CONTACT = "still_in_contact"  # kẻ lừa vẫn đang nhắn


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
    case_id: EntityId
    created_at: AwareDatetime
    consent_at: AwareDatetime  # F-09: phải đồng ý trước khi tải
    helper: Helper | None = None
    narrative: NarrativeFacts | None = None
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
    evidence_ids: list[EntityId]


class NarrativeSubmitted(BaseModel):
    type: Literal["narrative_submitted"] = "narrative_submitted"


class FieldsConfirmed(BaseModel):
    type: Literal["fields_confirmed"] = "fields_confirmed"
    transaction_ids: list[EntityId]


class QuestionAnswered(BaseModel):
    """B đã cập nhật trường, đánh dấu trùng hoặc thêm ảnh trước khi gửi sự kiện này."""

    type: Literal["question_answered"] = "question_answered"
    question_id: EntityId
    skipped: bool = False


class PlanItemToggled(BaseModel):
    type: Literal["plan_item_toggled"] = "plan_item_toggled"
    item_id: str
    done: bool


CaseEvent = Annotated[
    Union[EvidenceUploaded, NarrativeSubmitted, FieldsConfirmed, QuestionAnswered, PlanItemToggled],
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


class ExclusionReason(StrEnum):
    MISSING_DATA = "missing_data"  # thiếu chiều hoặc số tiền
    UNCONFIRMED = "unconfirmed"  # chưa xác nhận số tiền, chiều hoặc "thuộc vụ lừa"
    NOT_RELATED = "not_related"  # người dùng nói không thuộc vụ lừa
    DUPLICATE = "duplicate"  # người dùng xác nhận là bản trùng
    POSSIBLE_DUPLICATE = "possible_duplicate"  # nghi trùng, chờ người dùng trả lời


class DamageSummary(BaseModel):
    confirmed_only: bool  # True: con số chính thức cho hồ sơ; False: tạm tính
    total_out_vnd: int = Field(ge=0)
    total_in_vnd: int = Field(ge=0)
    net_loss_vnd: int = Field(ge=0)
    counted_transaction_ids: list[str]
    excluded_transaction_ids: list[str]
    excluded_reasons: dict[str, ExclusionReason]
    out_by_counterparty_vnd: dict[str, int]  # khóa "unknown" khi chưa có hoặc chưa xác nhận số tài khoản


class TimelineEntry(BaseModel):
    transaction_id: str
    occurred_at: AwareDatetime  # luôn theo giờ Việt Nam
    direction: Direction
    amount_vnd: int
    counterparty_account: str | None
    running_net_out_vnd: int  # có thể âm: kẻ lừa thường trả "lãi" trước


class Timeline(BaseModel):
    """Cùng tập giao dịch với `compute_damage`. Giao dịch chưa có giờ nằm trong `untimed_transaction_ids`."""

    entries: list[TimelineEntry]
    untimed_transaction_ids: list[str]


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
    # Văn bản có dạng lời cảnh báo ("đó là lừa đảo"): luật mạnh bị hạ xuống MEDIUM.
    warning_context: bool = False
    source: Literal["rules", "rules+model"] = "rules"
