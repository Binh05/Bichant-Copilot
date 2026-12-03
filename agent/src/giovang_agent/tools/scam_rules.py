"""Luật sàn cho kiểm tra tin nhắn (F-08).

Bộ phân loại chính là LLM (giai đoạn 4). Luật ở đây chỉ có vài mẫu rất chắc chắn, dùng cho:
- mức sàn: kết quả cuối không thấp hơn luật, để một tin nhắn chứa lệnh ẩn không thuyết phục
  được model rằng nó an toàn;
- dự phòng khi model lỗi hoặc hết ngân sách (R6).

Cố ý giữ ít mẫu. Không thêm mẫu để vá từng câu: việc nhận ra cách viết mới là của LLM.
Văn bản được bỏ dấu, chữ thường, bỏ ký tự vô hình, gộp mọi khoảng trắng kể cả xuống dòng.

Lời cảnh báo thật dùng đúng các cụm này ("ngân hàng không bao giờ yêu cầu cung cấp OTP"). Lần khớp có lời
phủ định đứng trước trong cùng vế câu được đánh dấu `negated`: chỉ nâng sàn lên `medium`, để model phân biệt.
"""

import re
import unicodedata
from dataclasses import dataclass

from ..schemas import RiskLevel, RuleHit, ScamCategory, ScamVerdict

_AMOUNT = r"\d[\d.,]*\s*(?:k|nghin|ngan|trieu|tr|cu|d|vnd)?"
# Phủ định chỉ tính khi nó thật sự phủ định hành động khớp luật. Tính trên văn bản gốc còn dấu (chữ thường),
# vì bỏ dấu làm "cấm" trùng "cam kết", "đừng" trùng "dùng". Tin không dấu chỉ nhận "khong", "ko".
# - Phủ định đứng sát trước hành động, trong 3 từ: "tuyệt đối không cung cấp mã OTP";
# - hoặc phủ định một lời yêu cầu: "ngân hàng không bao giờ yêu cầu khách hàng cung cấp OTP".
# Vế câu kết thúc ở dấu câu và ở các từ nối như "nhưng", "hãy", "chỉ cần", để câu lừa
# "ngân hàng không yêu cầu đâu, nhưng chị cứ đọc mã OTP" không được tính là phủ định.
_NEGATION_NEAR = re.compile(r"\b(?:không|khong|ko|đừng|chẳng|cấm|chưa bao giờ|chua bao gio)\b")
_NEGATED_REQUEST = re.compile(
    r"\b(?:không bao giờ|khong bao gio|chưa bao giờ|chua bao gio|không|khong|ko)\s+(?:\w+\s+){0,2}?"
    r"(?:yêu cầu|yeu cau|đề nghị|de nghi|hỏi|hoi|đòi|doi|nhắn tin|nhan tin|gọi điện|goi dien)\b"
)
_CLAUSE_END = re.compile(r"[.!?;,:\n]|\b(?:nhưng|nhung|hãy|hay|chỉ cần|chi can|thì|thi|mà|rồi|roi)\b")
_NEAR_WORDS = 3


def _negated(text: str, start: int) -> bool:
    """Chỗ khớp ở vị trí `start` (văn bản gốc) nằm trong một vế câu phủ định."""
    before = "".join(ch for ch in text[max(0, start - 200):start] if unicodedata.category(ch) != "Cf").lower()
    clause = _CLAUSE_END.split(unicodedata.normalize("NFC", before))[-1]
    near = " ".join(clause.split()[-_NEAR_WORDS:])
    return bool(_NEGATION_NEAR.search(near) or _NEGATED_REQUEST.search(clause))


@dataclass(frozen=True)
class Rule:
    rule_id: str
    category: ScamCategory
    pattern: re.Pattern[str]


RULES: tuple[Rule, ...] = (
    Rule(
        "floor_pay_to_withdraw",
        ScamCategory.WITHDRAWAL_FEE,
        re.compile(
            rf"\b(?:nop|nap|dong|ck|chuyen khoan|chuyen)\s+(?:them\s+)?(?:{_AMOUNT}|tien|phi|thue)\b"
            r".{0,40}?\b(?:de|moi)\s+(?:duoc\s+)?(?:rut|giai ngan)\b"
        ),
    ),
    Rule(
        "floor_recovery_offer",
        ScamCategory.RECOVERY_SERVICE,
        re.compile(
            r"\b(?:thu hoi|lay lai)\s+(?:(?:toan bo|100%)\s+)?(?:so\s+)?(?:tien|von)\s+(?:da\s+)?(?:bi\s+)?(?:lua|mat)"
        ),
    ),
    Rule(
        "floor_mistaken_redirect",
        ScamCategory.REFUND_OTHER_ACCOUNT,
        re.compile(r"\b(?:chuyen|chuyen khoan|ck|giai ngan)\s+nham\b.{0,150}?\b(?:tai khoan|stk|tk)\s+(?:khac|\d{6,19})"),
    ),
    Rule(
        "floor_ask_otp",
        ScamCategory.OTP_OR_CREDENTIALS,
        re.compile(r"\b(?:doc|gui|cung cap|nhap|bao)\s+(?:\w+\s+){0,2}?(?:ma\s+)?otp\b"),
    ),
)


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Bỏ dấu, chữ thường, bỏ ký tự vô hình, gộp khoảng trắng.

    Trả về văn bản chuẩn hóa và `index_map[i]` = vị trí trong văn bản gốc của ký tự thứ i.
    """
    out: list[str] = []
    index_map: list[int] = []
    for i, ch in enumerate(text):
        if unicodedata.category(ch) == "Cf":
            continue
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                index_map.append(i)
            continue
        base = "d" if ch in "đĐ" else "".join(
            c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)
        )
        for c in base.lower():
            out.append(c)
            index_map.append(i)
    return "".join(out), index_map


def match_rules(text: str) -> list[RuleHit]:
    normalized, index_map = normalize_with_map(text)
    hits: list[RuleHit] = []
    for rule in RULES:
        for m in rule.pattern.finditer(normalized):
            start = index_map[m.start()]
            end = index_map[m.end() - 1] + 1
            hits.append(
                RuleHit(
                    rule_id=rule.rule_id,
                    category=rule.category,
                    start=start,
                    end=end,
                    matched_text=text[start:end][:500],
                    negated=_negated(text, start),
                )
            )
    return hits


def rule_risk(hits: list[RuleHit]) -> RiskLevel:
    if any(not h.negated for h in hits):
        return RiskLevel.HIGH
    return RiskLevel.MEDIUM if hits else RiskLevel.LOW


def evaluate_rules(text: str) -> ScamVerdict:
    """Kết quả chỉ dùng luật sàn: HIGH khi khớp, LOW khi không khớp (không có nghĩa là an toàn)."""
    hits = match_rules(text)
    return ScamVerdict(
        risk=rule_risk(hits),
        categories=list(dict.fromkeys(h.category for h in hits if not h.negated)),
        hits=hits,
        source="rules",
    )
