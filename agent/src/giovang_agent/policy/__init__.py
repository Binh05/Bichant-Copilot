"""Lớp chặn số liệu: mọi con số trong văn bản model viết cho người dùng phải có trong dữ liệu của vụ.

Model có thể bịa số tiền, số điện thoại hay số tài khoản. `tools.sanitize_text` đã xóa số điện
thoại, số tài khoản và link. Lớp này bắt phần còn lại: số tiền, năm, số lượng không khớp vụ.
Số nhỏ (tới `SMALL_NUMBER_LIMIT`) luôn được phép: giờ, phút, ngày, tháng, số lần, "30 phút".
"""

import re
from collections.abc import Iterable
from datetime import datetime

from ..schemas import Transaction
from ..tools import build_timeline, case_facts, compute_damage
from ..tools._time import to_vn
from ..tools.money import is_in_case

SMALL_NUMBER_LIMIT = 100

# "5.000.000" hoặc "5,000,000" (nhóm nghìn), "1,5" hoặc "1.5" (thập phân), "2026".
_NUMBER = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d{1,2})?)(?![\d])")
_SCALE = re.compile(r"\s*(tỷ|tỉ|triệu|tr|nghìn|ngàn|k)(?![a-zà-ỹ])", re.IGNORECASE)
_SCALES = {"tỷ": 10**9, "tỉ": 10**9, "triệu": 10**6, "tr": 10**6, "nghìn": 10**3, "ngàn": 10**3, "k": 10**3}
# Số tiền viết bằng chữ ("bảy triệu", "hai trăm nghìn"): không kiểm được nên coi là số lạ.
_DIGIT_WORDS = "một|hai|ba|bốn|tư|năm|lăm|sáu|bảy|bẩy|tám|chín|mười|mươi|trăm|linh|lẻ|mốt|rưỡi"
_WORD_AMOUNT = re.compile(
    rf"(?<![a-zà-ỹ])(?:{_DIGIT_WORDS})(?:\s+(?:{_DIGIT_WORDS}))*\s+(?:tỷ|tỉ|triệu|nghìn|ngàn)(?![a-zà-ỹ])",
    re.IGNORECASE,
)


def _parse(text: str, m: re.Match) -> tuple[str, float, int, int]:
    """(chuỗi, giá trị, vị trí kết thúc, đơn vị) của một con số và đơn vị đi sau nó."""
    token = m.group(1)
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", token):
        value: float = int(re.sub(r"[.,]", "", token))
    else:
        value = float(token.replace(",", "."))
    scale = _SCALE.match(text, m.end())
    if not scale:
        return token, value, m.end(), 1
    unit = _SCALES[scale.group(1).lower()]
    return token + scale.group(0), value * unit, scale.end(), unit


def number_values(text: str) -> list[tuple[str, int]]:
    """Các con số trong văn bản và giá trị của chúng, đã nhân đơn vị ("1,5 triệu" -> 1.500.000).

    Số ghép như "5 triệu 500 nghìn" được cộng thành một số.
    """
    matches = list(_NUMBER.finditer(text))
    found: list[tuple[str, int]] = []
    i = 0
    while i < len(matches):
        start = matches[i].start()
        token, value, end, unit = _parse(text, matches[i])
        while unit > 1 and i + 1 < len(matches) and not text[end:matches[i + 1].start()].strip():
            _, more, more_end, more_unit = _parse(text, matches[i + 1])
            if more_unit >= unit:
                break
            value, end, unit, i = value + more, more_end, more_unit, i + 1
            token = text[start:end]
        found.append((token.strip(), round(value)))
        i += 1
    return found


def unknown_numbers(text: str, allowed: Iterable[int]) -> list[str]:
    """Các con số lớn hơn `SMALL_NUMBER_LIMIT` không có trong `allowed`, và mọi số tiền viết bằng chữ."""
    allowed_set = set(allowed)
    bad = [token for token, value in number_values(text) if value > SMALL_NUMBER_LIMIT and value not in allowed_set]
    return bad + [m.group(0) for m in _WORD_AMOUNT.finditer(text)]


def allowed_numbers(transactions: Iterable[Transaction], *, now: datetime, confirmed_only: bool) -> set[int]:
    """Số tiền, tổng, số dư chạy, số lượng và năm của vụ: những số model được phép nhắc lại."""
    txs = list(transactions)
    allowed: set[int] = set()
    for tx in txs:
        if not is_in_case(tx):
            continue
        amount = tx.amount_vnd
        if amount.value is not None and (amount.confirmed or not confirmed_only):
            allowed.add(amount.value)
        moment = tx.occurred_at.value
        if moment is not None:
            allowed.add(to_vn(moment).year)
    damage = compute_damage(txs, confirmed_only=confirmed_only)
    allowed |= {damage.total_out_vnd, damage.total_in_vnd, damage.net_loss_vnd}
    allowed |= set(damage.out_by_counterparty_vnd.values())
    allowed |= {abs(e.running_net_out_vnd) for e in build_timeline(txs, confirmed_only=confirmed_only).entries}
    facts = case_facts(txs, now=now)
    allowed |= {facts.provisional_loss_vnd, facts.transfer_count, facts.recipient_account_count}
    if facts.minutes_since_last_transfer is not None:
        allowed.add(facts.minutes_since_last_transfer)
    allowed.add(to_vn(now).year)
    return allowed


__all__ = ["SMALL_NUMBER_LIMIT", "allowed_numbers", "number_values", "unknown_numbers"]
