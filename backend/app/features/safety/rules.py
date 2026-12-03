from enum import StrEnum
from typing import Final, Literal

ChecklistScenario = Literal["scam_transfer", "wrong_transfer"]
RiskLevel = Literal["low", "medium", "high"]
CheckedBy = Literal["ai", "rules"]


class ScamPattern(StrEnum):
    WITHDRAWAL_FEE = "WITHDRAWAL_FEE"
    RECOVERY_SERVICE_FEE = "RECOVERY_SERVICE_FEE"
    WRONG_TRANSFER_REDIRECT = "WRONG_TRANSFER_REDIRECT"
    OTP_OR_PASSWORD_REQUEST = "OTP_OR_PASSWORD_REQUEST"
    IMPERSONATION = "IMPERSONATION"
    URGENCY_PRESSURE = "URGENCY_PRESSURE"


AGENT_PATTERNS: Final[dict[str, ScamPattern]] = {
    "withdrawal_fee": ScamPattern.WITHDRAWAL_FEE,
    "recovery_service": ScamPattern.RECOVERY_SERVICE_FEE,
    "refund_other_account": ScamPattern.WRONG_TRANSFER_REDIRECT,
    "otp_or_credentials": ScamPattern.OTP_OR_PASSWORD_REQUEST,
    "impersonation": ScamPattern.IMPERSONATION,
}

CATEGORY_TEXT: Final[dict[str, str]] = {
    "withdrawal_fee": "Đòi nộp phí để rút tiền",
    "recovery_service": "Hứa lấy lại tiền đã mất",
    "refund_other_account": "Báo chuyển nhầm, đòi hoàn sang tài khoản khác",
    "impersonation": "Giả làm người khác (người quen, cơ quan, ngân hàng)",
    "otp_or_credentials": "Đòi mã OTP, mật khẩu",
    "phishing_link": "Đường link giả",
    "fake_loan": "Cho vay giả",
    "prize": "Trúng thưởng giả",
    "task_or_job": "Việc làm, nhiệm vụ cần đặt cọc",
    "investment": "Mời đầu tư",
    "shopping": "Mua bán, đặt cọc",
}

MATCHED_DISCLAIMER = "Đây là cảnh báo rủi ro, không phải kết luận pháp lý."
NO_MATCH_DISCLAIMER = (
    "Không phát hiện mẫu lừa đảo đã biết không đồng nghĩa nội dung an toàn. "
    "Đây là cảnh báo rủi ro, không phải kết luận pháp lý."
)
