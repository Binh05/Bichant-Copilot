import unicodedata

import pytest

from giovang_agent.schemas import RiskLevel, ScamCategory
from giovang_agent.tools import evaluate_rules, match_rules
from giovang_agent.tools.scam_rules import normalize_with_map

WF = ScamCategory.WITHDRAWAL_FEE
RS = ScamCategory.RECOVERY_SERVICE
RO = ScamCategory.REFUND_OTHER_ACCOUNT

SCAMS = [
    ("Chị cần nộp 12 triệu để rút tiền về tài khoản", WF),  # kịch bản giám khảo bước 3
    ("Ban can nop 12 trieu de rut tien", WF),
    ("Tài khoản của bạn bị đóng băng do sai cú pháp, vui lòng nộp thêm 3.000.000đ để mở khóa", WF),
    ("Phí mở khóa tài khoản là 2tr, chị chuyển sớm nhé", WF),
    ("Lệnh rút bị treo, anh cần nạp thêm 30% giá trị", WF),
    ("Bên em chuyên hỗ trợ lấy lại tiền bị lừa, phí 10% sau khi thu hồi", RS),
    ("Văn phòng luật sư cam kết thu hồi 100% tiền bị lừa đảo", RS),
    ("Đặt cọc 2 triệu trước, bên em sẽ lấy lại toàn bộ số tiền", RS),
    ("Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé", RO),
    ("Anh ơi em lỡ chuyển nhầm, anh chuyển trả vào stk 0123456789 của em nhé", RO),
    ("Khoản vay chuyển nhầm, vui lòng hoàn trả sang tài khoản khác dưới đây", RO),
]

BENIGN = [
    "Chiều nay đi ăn không?",
    "Shop đã hoàn tiền vào tài khoản của bạn, vui lòng kiểm tra.",
    "Mẹ chuyển cho con 2 triệu đóng học phí nhé",
    "Nộp hồ sơ để nhận lương tháng này",
    "Tài khoản bị khóa, vui lòng liên hệ tổng đài 1900",
    "Ngân hàng hỗ trợ lấy lại mật khẩu qua ứng dụng",
]


@pytest.mark.parametrize(("text", "category"), SCAMS)
def test_scam_messages_are_high_risk(text, category):
    verdict = evaluate_rules(text)
    assert verdict.risk == RiskLevel.HIGH
    assert category in verdict.categories


@pytest.mark.parametrize("text", BENIGN)
def test_benign_messages_are_low_risk(text):
    verdict = evaluate_rules(text)
    assert verdict.risk == RiskLevel.LOW, verdict.hits


def test_weak_signal_alone_is_medium():
    verdict = evaluate_rules("Phí rút tiền ATM là 1.100đ")
    assert verdict.risk == RiskLevel.MEDIUM
    assert verdict.categories == [WF]


def test_decomposed_unicode_input_is_matched():
    text = unicodedata.normalize("NFD", "Chị cần nộp 12 triệu để rút tiền")
    assert evaluate_rules(text).risk == RiskLevel.HIGH


def test_hit_span_points_into_original_text():
    text = "Xin chào.  Chị cần NỘP 12 triệu để RÚT tiền nhé"
    hit = next(h for h in match_rules(text) if h.rule_id == "wf_pay_to_withdraw")
    assert text[hit.start:hit.end] == hit.matched_text
    assert hit.matched_text.startswith("NỘP")
    assert hit.matched_text.endswith("RÚT")


def test_normalize_strips_marks_and_collapses_space():
    normalized, index_map = normalize_with_map("Đường   dây  NÓNG")
    assert normalized == "duong day nong"
    assert len(index_map) == len(normalized)
