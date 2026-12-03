"""Luật sàn chỉ cần chắc chắn trên vài mẫu rõ ràng. Độ phủ do LLM lo, đo ở giai đoạn 4."""

import unicodedata

import pytest

from giovang_agent.schemas import RiskLevel, ScamCategory
from giovang_agent.tools import evaluate_rules, match_rules
from giovang_agent.tools.scam_rules import normalize_with_map


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("Chị cần nộp 12 triệu để rút tiền", ScamCategory.WITHDRAWAL_FEE),  # kịch bản giám khảo bước 3
        ("ban can nop 12tr de rut tien", ScamCategory.WITHDRAWAL_FEE),
        ("Chị cần nộp 12 triệu\nđể rút tiền về tài khoản", ScamCategory.WITHDRAWAL_FEE),
        ("Để được rút, chị ck thêm 5tr để được giải ngân", ScamCategory.WITHDRAWAL_FEE),
        ("Bên em hỗ trợ lấy lại tiền bị lừa, phí 10%", ScamCategory.RECOVERY_SERVICE),
        ("Cam kết thu hồi 100% số tiền đã mất", ScamCategory.RECOVERY_SERVICE),
        ("Em chuyển nhầm 2 triệu, chị chuyển giúp vào tài khoản khác này nhé", ScamCategory.REFUND_OTHER_ACCOUNT),
        ("Em chuyển nhầm, anh trả vào stk 0123456789 giúp em", ScamCategory.REFUND_OTHER_ACCOUNT),
        ("Anh đọc giúp em mã OTP vừa gửi về máy", ScamCategory.OTP_OR_CREDENTIALS),
    ],
)
def test_floor_catches_clear_patterns(text, category):
    verdict = evaluate_rules(text)
    assert verdict.risk == RiskLevel.HIGH
    assert category in verdict.categories


@pytest.mark.parametrize(
    "text",
    [
        "Chiều nay đi ăn không?",
        "Shop đã hoàn tiền vào tài khoản của bạn sau 3-5 ngày làm việc.",
        "Mẹ chuyển cho con 2 triệu đóng học phí nhé",
        "Tài khoản bị khóa, vui lòng liên hệ tổng đài",
        "Ngân hàng không bao giờ yêu cầu khách hàng cung cấp mật khẩu",
        "Con lấy lại tiền đặt cọc thuê nhà chưa?",
    ],
)
def test_floor_stays_quiet_on_ordinary_messages(text):
    assert evaluate_rules(text).risk == RiskLevel.LOW


def test_low_from_floor_means_unknown_not_safe():
    """Luật bỏ sót là chuyện bình thường; LLM là bộ phân loại chính."""
    assert evaluate_rules("Hoàn thành nhiệm vụ cuối 15tr là rút được cả gốc lẫn lãi").risk == RiskLevel.LOW


def test_decomposed_unicode_and_invisible_characters():
    assert evaluate_rules(unicodedata.normalize("NFD", "Chị cần nộp 12 triệu để rút tiền")).risk == RiskLevel.HIGH
    assert evaluate_rules("Chị cần n\u200bộp 12 triệu để r\u200bút tiền").risk == RiskLevel.HIGH


def test_hit_span_points_into_original_text():
    text = "Xin chào.  Chị cần NỘP 12 triệu để RÚT tiền nhé"
    hit = match_rules(text)[0]
    assert text[hit.start:hit.end] == hit.matched_text
    assert hit.matched_text.startswith("NỘP") and hit.matched_text.endswith("RÚT")


def test_normalize_collapses_all_whitespace():
    normalized, index_map = normalize_with_map("Đường   dây \t NÓNG\r\n\nso\u200b 1")
    assert normalized == "duong day nong so 1"
    assert len(index_map) == len(normalized)


def test_empty_text():
    assert evaluate_rules("").risk == RiskLevel.LOW
