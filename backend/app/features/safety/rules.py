import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

ChecklistScenario = Literal["scam_transfer", "wrong_transfer"]
RiskLevel = Literal["low", "medium", "high"]


class ScamPattern(StrEnum):
    WITHDRAWAL_FEE = "WITHDRAWAL_FEE"
    RECOVERY_SERVICE_FEE = "RECOVERY_SERVICE_FEE"
    WRONG_TRANSFER_REDIRECT = "WRONG_TRANSFER_REDIRECT"
    OTP_OR_PASSWORD_REQUEST = "OTP_OR_PASSWORD_REQUEST"
    IMPERSONATION = "IMPERSONATION"
    URGENCY_PRESSURE = "URGENCY_PRESSURE"


@dataclass(frozen=True)
class ChecklistEntry:
    code: str
    priority: int
    title: str
    instructions: str


@dataclass(frozen=True)
class PatternAdvice:
    reason: str
    actions: tuple[str, ...]


@dataclass(frozen=True)
class PatternRule:
    pattern: ScamPattern
    expressions: tuple[re.Pattern[str], ...]
    negatable: bool = False


COMMON_CHECKLIST = (
    ChecklistEntry(
        "STOP_FURTHER_PAYMENT",
        100,
        "Không chuyển thêm tiền",
        "Không trả phí rút tiền, xác minh hoặc thu hồi.",
    ),
    ChecklistEntry(
        "CONTACT_PROVIDER_NOW",
        90,
        "Liên hệ ngân hàng hoặc ví ngay",
        "Yêu cầu tiếp nhận tra soát giao dịch.",
    ),
    ChecklistEntry(
        "PRESERVE_EVIDENCE",
        80,
        "Giữ nguyên chứng cứ",
        "Không xóa tin nhắn, ảnh hoặc mã giao dịch.",
    ),
)

SCENARIO_CHECKLIST: dict[ChecklistScenario, tuple[ChecklistEntry, ...]] = {
    "scam_transfer": (
        ChecklistEntry(
            "PROTECT_ACCOUNT_ACCESS",
            85,
            "Không cung cấp OTP hoặc mật khẩu",
            "Không đưa mã OTP, mật khẩu hoặc mã PIN cho bất kỳ ai, kể cả người tự xưng là nhân viên ngân hàng.",
        ),
        ChecklistEntry(
            "REJECT_RECOVERY_OFFERS",
            70,
            "Cảnh giác với dịch vụ thu hồi tiền",
            "Không trả phí trước cho người hứa lấy lại tiền.",
        ),
    ),
    "wrong_transfer": (
        ChecklistEntry(
            "NO_SECOND_TRANSFER",
            95,
            "Không chuyển hoàn sang tài khoản khác",
            "Chỉ làm việc qua ngân hàng hoặc ví đã thực hiện giao dịch. Không chuyển tiền sang tài khoản mới theo yêu cầu của người lạ.",
        ),
    ),
}

PATTERN_ADVICE: dict[ScamPattern, PatternAdvice] = {
    ScamPattern.WITHDRAWAL_FEE: PatternAdvice(
        "Nội dung yêu cầu chuyển thêm tiền trước khi nhận lại tiền.",
        ("Không chuyển thêm tiền.", "Không cung cấp OTP hoặc mật khẩu."),
    ),
    ScamPattern.RECOVERY_SERVICE_FEE: PatternAdvice(
        "Nội dung đòi trả phí trước cho dịch vụ thu hồi tiền.",
        ("Không trả phí trước cho dịch vụ thu hồi tiền.", "Liên hệ ngân hàng hoặc ví để được tra soát giao dịch."),
    ),
    ScamPattern.WRONG_TRANSFER_REDIRECT: PatternAdvice(
        "Nội dung yêu cầu hoàn tiền sang một tài khoản khác.",
        ("Không chuyển tiền sang tài khoản khác.", "Liên hệ ngân hàng hoặc ví đã thực hiện giao dịch."),
    ),
    ScamPattern.OTP_OR_PASSWORD_REQUEST: PatternAdvice(
        "Nội dung yêu cầu cung cấp OTP, mật khẩu hoặc mã xác thực.",
        ("Không cung cấp OTP hoặc mật khẩu.", "Chỉ liên hệ ngân hàng qua ứng dụng hoặc số điện thoại chính thức."),
    ),
    ScamPattern.IMPERSONATION: PatternAdvice(
        "Nội dung tự xưng là cán bộ, nhân viên hoặc cơ quan để tạo sức ép.",
        ("Tự gọi lại qua số điện thoại chính thức của đơn vị được nhắc đến.",),
    ),
    ScamPattern.URGENCY_PRESSURE: PatternAdvice(
        "Nội dung thúc ép phải hành động ngay hoặc đe dọa mất quyền lợi.",
        ("Dừng lại và không làm theo yêu cầu gấp.", "Hỏi người thân hoặc ngân hàng trước khi thực hiện."),
    ),
}

HIGH_SEVERITY_PATTERNS = frozenset(
    {
        ScamPattern.WITHDRAWAL_FEE,
        ScamPattern.RECOVERY_SERVICE_FEE,
        ScamPattern.WRONG_TRANSFER_REDIRECT,
        ScamPattern.OTP_OR_PASSWORD_REQUEST,
    }
)

WRONG_TRANSFER_GUIDANCE = (
    "Nếu cần hoàn tiền hoặc xử lý chuyển nhầm, hãy liên hệ ngân hàng hoặc ví đã thực hiện giao dịch để được tra soát. "
    "Không tự chuyển tiền sang tài khoản khác theo yêu cầu qua tin nhắn hoặc điện thoại."
)

MATCHED_DISCLAIMER = "Đây là cảnh báo rủi ro, không phải kết luận pháp lý."
NO_MATCH_DISCLAIMER = (
    "Không phát hiện mẫu lừa đảo đã biết không đồng nghĩa nội dung an toàn. "
    "Đây là cảnh báo rủi ro, không phải kết luận pháp lý."
)

_GAP = r"[^.!?]"
_AMOUNT = r"\d[\d.,]*\s*(?:k|tr|trieu|nghin|ngan|dong|vnd|d)"
_WITHDRAW = r"(?:rut|mo khoa|giai ngan|nhan lai|nhan duoc|lay lai)"
_CREDENTIAL = (
    r"(?:otp|ma xac thuc|ma xac minh|mat khau|password|passcode|ma pin|cvv|ma bao mat|ma kich hoat)"
)
_ACCOUNT_WORD = r"(?:tai khoan|so tai khoan|so tk|stk|tk)"


def _compile(*expressions: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(expression, re.ASCII) for expression in expressions)


PATTERN_RULES = (
    PatternRule(
        ScamPattern.WITHDRAWAL_FEE,
        _compile(
            rf"\b(?:nop|dong|tra|chuyen|nap|thanh toan)\b{_GAP}{{0,40}}\b(?:phi|thue|ky quy|dat coc|{_AMOUNT})\b"
            rf"{_GAP}{{0,40}}\b(?:de|moi|thi)\s+(?:duoc\s+|co the\s+|se\s+)?{_WITHDRAW}\b",
            r"\b(?:nop|dong|tra|chuyen|nap|thanh toan)\s+(?:them\s+)?(?:phi|thue|ky quy|dat coc)\s+"
            r"(?:rut|mo khoa|giai ngan|xac minh tai khoan)\b",
            rf"\b(?:rut tien|mo khoa|giai ngan)\b{_GAP}{{0,30}}\b(?:can|phai|yeu cau|bat buoc)\s+(?:phai\s+)?"
            rf"(?:nop|dong|tra|chuyen|nap|thanh toan)\b{_GAP}{{0,20}}\b(?:phi|thue|ky quy|dat coc)\b",
        ),
    ),
    PatternRule(
        ScamPattern.RECOVERY_SERVICE_FEE,
        _compile(
            rf"\b(?:thu hoi|truy thu|lay lai|hoan lai|giai toa)\b{_GAP}{{0,30}}\b(?:tien|tai san|von)\b"
            rf"{_GAP}{{0,60}}\b(?:phi|dat coc|ung truoc|tra truoc|nop truoc|chuyen truoc|thanh toan truoc|tam ung)\b",
            rf"\b(?:phi|dat coc|tien cong|tam ung)\b{_GAP}{{0,30}}\b(?:thu hoi|truy thu|lay lai)\b",
        ),
    ),
    PatternRule(
        ScamPattern.WRONG_TRANSFER_REDIRECT,
        _compile(
            rf"\b(?:hoan|tra lai|gui lai|chuyen lai|chuyen tra|chuyen hoan)\b{_GAP}{{0,40}}\b(?:sang|qua|vao|den)\b"
            rf"{_GAP}{{0,15}}\b(?:{_ACCOUNT_WORD}|vi)\s+(?:khac|moi|thu hai|\d)",
            rf"\b(?:chuyen nham|chuyen sai|gui nham|nham tien)\b{_GAP}{{0,80}}\b(?:hoan|tra lai|gui lai|chuyen lai|chuyen tra)\b"
            rf"{_GAP}{{0,40}}\b{_ACCOUNT_WORD}\b",
        ),
    ),
    PatternRule(
        ScamPattern.OTP_OR_PASSWORD_REQUEST,
        _compile(
            rf"\b(?:cung cap|gui|doc|chia se|nhap|dua|noi cho|bao cho|cho toi|cho em|cho minh|send|share|give|provide|tell)\b"
            rf"{_GAP}{{0,30}}\b{_CREDENTIAL}\b",
            rf"\b{_CREDENTIAL}\b{_GAP}{{0,30}}\b(?:cho toi|cho em|cho minh|cho nhan vien|de xac minh|de xac nhan|de nhan tien|de huy|de mo khoa)\b",
        ),
        negatable=True,
    ),
    PatternRule(
        ScamPattern.IMPERSONATION,
        _compile(
            r"\b(?:toi|em|anh|chi|minh|chung toi|ben toi)\s+(?:la|den tu|goi tu|thuoc)\s+"
            r"(?:can bo|cong an|canh sat|dieu tra vien|kiem sat vien|luat su|thanh tra|chuyen vien|"
            r"nhan vien\s+(?:ngan hang|ho tro|cskh|cham soc khach hang|bao mat|vi|cong ty))\b",
            rf"\b(?:co quan|phong|cuc|bo)\s+(?:cong an|dieu tra|an ninh|canh sat|toa an|vien kiem sat)\b{_GAP}{{0,60}}"
            r"\b(?:lien quan|vi pham|truy na|bi dieu tra|phong toa|dong bang)\b",
            rf"\b(?:lien quan|dinh liu|vi pham)\b{_GAP}{{0,20}}\b(?:rua tien|duong day|vu an|ma tuy)\b",
        ),
    ),
    PatternRule(
        ScamPattern.URGENCY_PRESSURE,
        _compile(
            rf"\bneu\s+(?:khong|ko|chua|cham)\b{_GAP}{{0,60}}\b(?:khoa|phong toa|dong bang|truy to|bi bat|mat tien|mat quyen|"
            r"huy tai khoan|huy the|cat sim)\b",
            rf"\b(?:phai|can|hay|yeu cau|vui long|bat buoc)\b{_GAP}{{0,20}}\b(?:chuyen|nop|dong|tra|gui|thanh toan|cung cap)\b"
            rf"{_GAP}{{0,40}}\b(?:ngay lap tuc|ngay bay gio|ngay hom nay|gap|trong vong \d+\s*(?:phut|gio|tieng)|"
            r"truoc \d+\s*(?:h|gio|phut)|trong \d+\s*(?:phut|gio|tieng))\b",
        ),
    ),
)

_CLAUSE_BREAK = re.compile(r"[^\w\s]", re.ASCII)
_NEGATION_CUES = frozenset({"khong", "ko", "dung", "cam", "tranh"})
_NEGATION_FILLER = frozenset(
    {
        "bao", "gio", "yeu", "cau", "doi", "hoi", "ai", "ban", "quy", "khach", "hang", "nguoi",
        "can", "phai", "nen", "duoc", "phep", "tu", "nhan", "vien", "ngan", "cong", "ty", "bat",
        "ky", "nao", "hinh", "thuc", "nhu", "voi", "qua", "co", "the", "cho", "de", "va", "hoac",
        "cung", "cap", "gui", "doc", "chia", "se", "nhap", "dua", "noi", "otp", "ma", "xac",
        "minh", "mat", "khau", "password", "passcode", "pin", "cvv", "kich", "hoat",
    }
)
_CONDITIONAL_PREFIX = "neu"
_CONDITIONAL_SUFFIX = frozenset({"thi", "nen", "moi"})
_MAX_NEGATION_DISTANCE = 8
_MAX_SUFFIX_TOKENS = 6
def normalize_text(text: str) -> str:
    composed = unicodedata.normalize("NFKC", text).lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", composed)
    visible = "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character) and unicodedata.category(character) != "Cf"
    )
    return re.sub(r"\s+", " ", visible).strip()


def _is_negated(text: str, match: re.Match[str]) -> bool:
    tokens = _CLAUSE_BREAK.split(text[: match.start()])[-1].split()
    for position in range(len(tokens) - 1, -1, -1):
        token = tokens[position]
        if token in _NEGATION_CUES:
            return _CONDITIONAL_PREFIX not in tokens[:position] and not _has_conditional_suffix(text, match)
        if len(tokens) - position > _MAX_NEGATION_DISTANCE or token not in _NEGATION_FILLER:
            return False
    return False
def _has_conditional_suffix(text: str, match: re.Match[str]) -> bool:
    suffix = _CLAUSE_BREAK.split(text[match.end() :])[0].split()[:_MAX_SUFFIX_TOKENS]
    return any(token in _CONDITIONAL_SUFFIX for token in suffix)
def _rule_matches(rule: PatternRule, text: str) -> bool:
    for expression in rule.expressions:
        for match in expression.finditer(text):
            if rule.negatable and _is_negated(text, match):
                continue
            return True
    return False
def detect_patterns(content: str) -> tuple[ScamPattern, ...]:
    text = normalize_text(content)
    return tuple(rule.pattern for rule in PATTERN_RULES if _rule_matches(rule, text))


def assess_risk(patterns: tuple[ScamPattern, ...]) -> RiskLevel:
    if not patterns:
        return "low"
    if len(patterns) > 1 or patterns[0] in HIGH_SEVERITY_PATTERNS:
        return "high"
    return "medium"


def checklist_entries(scenario: ChecklistScenario | None) -> tuple[ChecklistEntry, ...]:
    extra = SCENARIO_CHECKLIST.get(scenario, ()) if scenario else ()
    return tuple(sorted((*COMMON_CHECKLIST, *extra), key=lambda entry: -entry.priority))
