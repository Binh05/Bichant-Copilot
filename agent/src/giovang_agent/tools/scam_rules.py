"""Luật nhận diện lừa lần hai (F-08), chạy trước và độc lập với model.

Văn bản được chuẩn hóa (bỏ dấu, chữ thường, gộp khoảng trắng) để bắt cả tin nhắn
viết không dấu. Vị trí khớp được ánh xạ ngược về văn bản gốc để giao diện tô sáng.

Mức rủi ro: có luật mạnh là HIGH, chỉ có luật yếu là MEDIUM, không khớp là LOW.
Model ở giai đoạn 4 được nâng mức, không được hạ dưới mức của luật mạnh.
"""

import re
import unicodedata
from dataclasses import dataclass

from ..schemas import RiskLevel, RuleHit, RuleStrength, ScamCategory, ScamVerdict

_WF = ScamCategory.WITHDRAWAL_FEE
_RS = ScamCategory.RECOVERY_SERVICE
_RO = ScamCategory.REFUND_OTHER_ACCOUNT
_STRONG = RuleStrength.STRONG
_WEAK = RuleStrength.WEAK

# Tài khoản "khác" hoặc "của kẻ đòi tiền". Không gồm "của bạn/anh/chị" vì cửa hàng
# hoàn tiền hợp lệ cũng viết "hoàn tiền vào tài khoản của bạn".
_OTHER_ACCOUNT = (
    r"(?:tai khoan|stk|tk)(?:\s+\d{6,19})?\s+"
    r"(?:khac|nay|sau|duoi day|moi|nguoi nha|cua (?:em|minh|toi|ben em|cong ty))\b"
)


@dataclass(frozen=True)
class Rule:
    rule_id: str
    category: ScamCategory
    strength: RuleStrength
    pattern: re.Pattern[str]


def _rule(rule_id: str, category: ScamCategory, strength: RuleStrength, pattern: str) -> Rule:
    return Rule(rule_id, category, strength, re.compile(pattern))


RULES: tuple[Rule, ...] = (
    # Đòi nộp tiền để rút tiền
    _rule(
        "wf_pay_to_withdraw",
        _WF,
        _STRONG,
        r"\b(?:nop|dong|nap|chuyen|thanh toan|bo them|gui them)\b[^\n]{0,60}?"
        r"\b(?:de|moi|thi moi|truoc khi|roi moi|sau do moi)\b[^\n]{0,20}?"
        r"\b(?:rut|giai ngan|nhan lai tien|nhan ve)\b",
    ),
    _rule(
        "wf_unlock_fee",
        _WF,
        _STRONG,
        r"\b(?:phi|thue|tien)\s+(?:mo khoa|kich hoat|xac minh|nang cap|giai ngan|bao lanh"
        r"|dong bang|bao hiem khoan vay)\b",
    ),
    _rule(
        "wf_frozen_then_pay",
        _WF,
        _STRONG,
        r"\b(?:tai khoan|vi dien tu|lenh rut)\b[^\n]{0,30}?\b(?:dong bang|bi khoa|bi treo|bi loi)\b"
        r"[^\n]{0,60}?\b(?:nop|dong|chuyen|nap)\b",
    ),
    _rule("wf_withdraw_fee_phrase", _WF, _WEAK, r"\bphi rut tien\b"),
    _rule("wf_wrong_syntax", _WF, _WEAK, r"\b(?:sai cu phap|thao tac sai|nhap sai thong tin|sai noi dung)\b"),
    # "Dịch vụ thu hồi tiền"
    _rule(
        "rs_recovery_offer",
        _RS,
        _STRONG,
        r"\b(?:ho tro|dich vu|nhan|giup)\s+(?:thu hoi|lay lai|lay ve|doi lai)\s+"
        r"(?:tien|so tien|tai san|khoan tien)\b",
    ),
    _rule(
        "rs_upfront_fee",
        _RS,
        _STRONG,
        r"\b(?:thu hoi|lay lai|lay ve|doi lai)\b[^\n]{0,50}?"
        r"\b(?:phi|chi phi|dat coc|tam ung|hoa hong|dong truoc|ung truoc)\b"
        r"|\b(?:phi|chi phi|dat coc|tam ung|dong truoc|ung truoc)\b[^\n]{0,50}?"
        r"\b(?:thu hoi|lay lai|lay ve)\b",
    ),
    _rule(
        "rs_guarantee",
        _RS,
        _STRONG,
        r"\b(?:cam ket|dam bao|chac chan)\b[^\n]{0,40}?\b(?:thu hoi|lay lai|lay ve)\b",
    ),
    _rule(
        "rs_authority_claim",
        _RS,
        _WEAK,
        r"\b(?:luat su|can bo|cong an|thanh tra|hacker|ky thuat vien)\b",
    ),
    # "Chuyển nhầm" rồi đòi hoàn sang tài khoản khác
    _rule("ro_mistaken_transfer_redirect", _RO, _STRONG, r"\bchuyen nham\b[^\n]{0,150}?\b" + _OTHER_ACCOUNT),
    _rule(
        "ro_refund_redirect",
        _RO,
        _STRONG,
        r"\b(?:hoan|tra|chuyen tra|chuyen lai)\b[^\n]{0,40}?\b(?:sang|vao|qua|ve)\s+(?:so\s+)?"
        + _OTHER_ACCOUNT,
    ),
    _rule("ro_mistaken_transfer", _RO, _WEAK, r"\bchuyen nham\b"),
)


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Bỏ dấu, chữ thường, gộp khoảng trắng.

    Trả về văn bản chuẩn hóa và mảng `index_map` với `index_map[i]` là vị trí trong
    văn bản gốc của ký tự thứ i sau chuẩn hóa.
    """
    out: list[str] = []
    index_map: list[int] = []
    for i, ch in enumerate(text):
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                index_map.append(i)
            continue
        if ch in "đĐ":
            base = "d"
        else:
            base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))
        for c in base.lower():
            out.append(c)
            index_map.append(i)
    return "".join(out), index_map


def match_rules(text: str) -> list[RuleHit]:
    normalized, index_map = normalize_with_map(text)
    hits: list[RuleHit] = []
    for rule in RULES:
        for m in rule.pattern.finditer(normalized):
            if m.start() == m.end():
                continue
            start = index_map[m.start()]
            end = index_map[m.end() - 1] + 1
            hits.append(
                RuleHit(
                    rule_id=rule.rule_id,
                    category=rule.category,
                    strength=rule.strength,
                    start=start,
                    end=end,
                    matched_text=text[start:end][:500],
                )
            )
    return hits


def evaluate_rules(text: str) -> ScamVerdict:
    hits = match_rules(text)
    if any(h.strength == RuleStrength.STRONG for h in hits):
        risk = RiskLevel.HIGH
    elif hits:
        risk = RiskLevel.MEDIUM
    else:
        risk = RiskLevel.LOW
    categories = list(dict.fromkeys(h.category for h in hits))
    return ScamVerdict(risk=risk, categories=categories, hits=hits)
