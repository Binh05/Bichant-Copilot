"""Luật nhận diện lừa lần hai (F-08), chạy trước và độc lập với model.

Văn bản được chuẩn hóa (bỏ dấu, chữ thường, bỏ ký tự vô hình, gộp khoảng trắng nhưng giữ
xuống dòng) để bắt cả tin viết không dấu. Mỗi luật chỉ khớp trong một dòng, trừ luật
"chuyển nhầm" được vắt qua một lần xuống dòng. Vị trí khớp được ánh xạ về văn bản gốc.

Mức rủi ro: có luật mạnh là HIGH, chỉ có luật yếu là MEDIUM, không khớp là LOW.
Văn bản có dạng lời cảnh báo ("đó là lừa đảo") thì HIGH hạ xuống MEDIUM.
Model ở giai đoạn 4 được nâng mức, không được hạ dưới mức của luật mạnh.

Luật là mức sàn, không phải bộ nhận diện đầy đủ: kẻ lừa đổi cách viết là luật trượt.
Bộ tin nhắn đo đạc nằm ở `eval/messages.jsonl`.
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

# Người trong nhà: "chuyển tiền cho con để con rút" là chuyện bình thường.
_FAMILY = r"(?:con|me|bo|ba|ma|chau|ong|vo|chong)"
_NOT_TO_FAMILY = rf"(?![^\n]{{0,20}}\bcho\s+{_FAMILY}\b)"

# Trả tiền: động từ phải đi với tiền, phí, thuế, một con số hoặc "thêm",
# để "nộp hồ sơ", "nộp CMND", "500.000 đồng" (bỏ dấu thành "dong") không khớp.
_PAY = (
    r"(?:(?:nop|nap|dong|ck|chuyen khoan|chuyen|gui|thanh toan|hoan tat)\s+"
    r"(?:them\b|(?:them\s+)?(?:tien|phi|thue|khoan|so tien|\d))|bo them)"
)

# Lấy lại tiền: phải có đối tượng là tiền, để "lấy lại mật khẩu", "lấy lại xe",
# "lấy lại tiền cọc" không khớp.
_RECOVER = (
    r"(?:thu hoi|lay lai|lay ve|doi lai)\s+(?:duoc\s+)?(?:(?:toan bo|het|100%)\s+)?(?:so\s+)?"
    r"(?:tien(?!\s+(?:coc|dat coc|thua|thoi))|khoan tien|tai san|\d)"
)

_MISTAKE = r"(?:chuyen|chuyen khoan|chuyen tien|ck|gui|giai ngan|nap|ban)\s+nham"

# Tài khoản do người đòi tiền chỉ định. Không gồm "của bạn/anh/chị", "này", "mới", "sau",
# vì tin hoàn tiền hợp lệ hay viết "hoàn vào tài khoản của bạn sau 3-5 ngày".
_REDIRECT_TARGET = (
    r"(?:(?:tai khoan|stk|tk)\s+(?:khac|duoi day|nguoi nha"
    r"|cua (?:em|minh|toi|ben em|cong ty|nhan vien|ben thu hoi|bo phan))\b"
    r"|(?:tai khoan|stk|tk|so)\s*:?\s*\d{6,19}"
    r"|gui\s+(?:so\s+)?(?:tai khoan|stk|tk)\b)"
)

# Lời cảnh báo, không phải lời đòi tiền. Không gồm "cảnh báo", "đừng tin" vì kẻ lừa cũng dùng.
_WARNING = re.compile(
    r"\b(?:(?:do|day|chinh) la (?:lua dao|thu doan|chieu lua)"
    r"|tuyet doi khong (?:chuyen|nop|cung cap)"
    r"|(?:dung|khong) (?:chuyen|nop|cung cap) (?:them )?(?:tien|ma|otp|phi))\b"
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
    # --- Đòi nộp tiền để rút tiền ---
    _rule(
        "wf_pay_to_withdraw",
        _WF,
        _STRONG,
        rf"\b{_PAY}{_NOT_TO_FAMILY}[^\n]{{0,60}}?\b(?:de|moi|thi moi|truoc khi|roi moi|sau do moi)\b"
        r"[^\n]{0,20}?\b(?:rut|giai ngan|nhan (?:duoc\s+)?(?:lai\s+)?(?:tien|thuong|hoa hong|von))\b",
    ),
    _rule(
        "wf_withdraw_then_pay",
        _WF,
        _STRONG,
        r"\b(?:de|muon)\s+(?:co the\s+)?(?:rut|giai ngan|nhan (?:duoc\s+)?(?:tien|thuong|hoa hong))\b"
        rf"[^\n]{{0,40}}?\b(?:{_PAY}|(?:hoan tat|thanh toan|dong|nop)\s+(?:cac\s+)?(?:phi|thue|khoan phi)"
        r"|phi xu ly|phi giai ngan|phi bao lanh)",
    ),
    _rule(
        "wf_unlock_fee",
        _WF,
        _STRONG,
        r"\b(?:phi|thue|tien)\s+(?:mo khoa|xac minh|giai ngan|bao lanh|dong bang|bao hiem khoan vay"
        r"|kich hoat (?:tai khoan|khoan vay|lenh rut|vi)|nang cap (?:tai khoan|vip|lenh rut|vi))\b",
    ),
    _rule(
        "wf_frozen_then_pay",
        _WF,
        _STRONG,
        r"\b(?:tai khoan|vi dien tu|lenh rut|khoan vay|ho so vay)\b[^\n]{0,30}?"
        rf"\b(?:dong bang|bi khoa|bi treo|bi loi|tam giu)\b[^\n]{{0,60}}?\b{_PAY}",
    ),
    _rule(
        "wf_pay_withdraw_fee",
        _WF,
        _STRONG,
        r"\b(?:nop|dong|chuyen|ck|thanh toan|hoan tat)\s+(?:them\s+)?phi\s+(?:rut tien|giai ngan)\b",
    ),
    _rule("wf_withdraw_fee_phrase", _WF, _WEAK, r"\bphi rut tien\b"),
    _rule("wf_activation_fee", _WF, _WEAK, r"\bphi\s+(?:kich hoat|nang cap)\b"),
    _rule("wf_wrong_syntax", _WF, _WEAK, r"\b(?:sai cu phap|thao tac sai|nhap sai thong tin|sai noi dung)\b"),
    # --- "Dịch vụ thu hồi tiền" ---
    _rule(
        "rs_recovery_offer",
        _RS,
        _STRONG,
        rf"(?<!ngan hang )\b(?:ho tro|dich vu|nhan|giup)\s+(?:(?:ban|anh|chi|em|quy khach)\s+)?{_RECOVER}",
    ),
    _rule(
        "rs_provider_can_recover",
        _RS,
        _STRONG,
        r"\b(?:ben (?:em|minh|toi)|chung toi|van phong|cong ty|doi ngu|chuyen gia)\b[^\n]{0,30}?"
        rf"\b(?:co the|se|cam ket|dam bao)\s+(?:giup\s+\w+\s+)?{_RECOVER}",
    ),
    _rule(
        "rs_upfront_fee",
        _RS,
        _STRONG,
        rf"\b{_RECOVER}[^\n]{{0,50}}?\b(?:phi|chi phi|hoa hong|tam ung|dong truoc|ung truoc)\b"
        rf"|\b(?:phi|chi phi|dat coc|coc truoc|tam ung|dong truoc|ung truoc)\b[^\n]{{0,50}}?\b{_RECOVER}",
    ),
    _rule("rs_guarantee", _RS, _STRONG, rf"\b(?:cam ket|dam bao|chac chan)\b[^\n]{{0,40}}?\b{_RECOVER}"),
    _rule("rs_authority_claim", _RS, _WEAK, r"\b(?:luat su|can bo|cong an|thanh tra|hacker|ky thuat vien)\b"),
    # --- "Chuyển nhầm" rồi đòi hoàn sang tài khoản khác ---
    _rule(
        "ro_mistaken_transfer_redirect",
        _RO,
        _STRONG,
        rf"\b{_MISTAKE}\b(?:[^\n]|\n(?!\n)){{0,200}}?\b(?:{_REDIRECT_TARGET}|(?:tai khoan|stk|tk)\s+(?:nay|moi)\b)",
    ),
    _rule(
        "ro_refund_redirect",
        _RO,
        _STRONG,
        r"\b(?:hoan|tra|chuyen tra|chuyen lai|hoan tra|hoan lai)\b[^\n]{0,40}?\b(?:sang|vao|qua|ve)\s+(?:so\s+)?"
        + _REDIRECT_TARGET,
    ),
    _rule("ro_mistaken_transfer", _RO, _WEAK, rf"\b{_MISTAKE}\b"),
)


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Bỏ dấu, chữ thường, bỏ ký tự vô hình, gộp khoảng trắng, giữ xuống dòng.

    Trả về văn bản chuẩn hóa và mảng `index_map` với `index_map[i]` là vị trí trong
    văn bản gốc của ký tự thứ i sau chuẩn hóa.
    """
    out: list[str] = []
    index_map: list[int] = []

    def emit(c: str, i: int) -> None:
        out.append(c)
        index_map.append(i)

    for i, ch in enumerate(text):
        if unicodedata.category(ch) == "Cf":  # ký tự rộng 0, soft hyphen
            continue
        if ch == "\n":
            if out and out[-1] == " ":
                out.pop()
                index_map.pop()
            if out[-2:] != ["\n", "\n"]:
                emit("\n", i)
            continue
        if ch.isspace():
            if out and out[-1] not in " \n":
                emit(" ", i)
            continue
        if ch in "đĐ":
            base = "d"
        else:
            base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))
        for c in base.lower():
            emit(c, i)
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
    warning = bool(_WARNING.search(normalize_with_map(text)[0]))
    if any(h.strength == RuleStrength.STRONG for h in hits):
        risk = RiskLevel.MEDIUM if warning else RiskLevel.HIGH
    elif hits:
        risk = RiskLevel.MEDIUM
    else:
        risk = RiskLevel.LOW
    categories = list(dict.fromkeys(h.category for h in hits))
    return ScamVerdict(risk=risk, categories=categories, hits=hits, warning_context=warning and bool(hits))
