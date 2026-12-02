"""Lời cảnh báo thật dùng cùng cụm từ với tin lừa: luật sàn không được ép chúng lên "nguy hiểm"."""

import pytest

from giovang_agent.checker import check_message
from giovang_agent.schemas import RiskLevel
from giovang_agent.tools import evaluate_rules


@pytest.mark.parametrize("text", [
    "Ngân hàng KHÔNG BAO GIỜ yêu cầu khách hàng cung cấp OTP qua điện thoại.",
    "Tuyệt đối không cung cấp mã OTP cho bất kỳ ai.",
])
def test_warnings_only_raise_the_floor_to_medium(text):
    verdict = evaluate_rules(text)
    assert verdict.risk == RiskLevel.MEDIUM and all(h.negated for h in verdict.hits)


@pytest.mark.parametrize("text", [
    "Em đọc mã OTP cho anh nhé, đừng lo.",
    "Đừng lo, chị cung cấp mã OTP cho em để em hủy giao dịch.",
    "Không sao đâu chị, chị nộp thêm 2 triệu để được rút tiền là xong.",
])
def test_real_demands_stay_high(text):
    assert evaluate_rules(text).risk == RiskLevel.HIGH


def test_rules_only_verdict_for_a_genuine_warning_is_not_high():
    verdict = check_message(None, text="Ngân hàng không bao giờ yêu cầu bạn cung cấp mã OTP.")
    assert verdict.risk == RiskLevel.MEDIUM and verdict.categories == []
