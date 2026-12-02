import logging

import pytest

from app.features.safety.api import ScamCheckRequest, check_scam_message
from app.features.safety.rules import MATCHED_DISCLAIMER, NO_MATCH_DISCLAIMER
from app.features.safety.schemas import MAX_MESSAGE_LENGTH
from app.features.safety.tests.support import API_PREFIX, assert_envelope

CHECK_URL = f"{API_PREFIX}/scam-checks/message"

PATTERN_SAMPLES = [
    ("WITHDRAWAL_FEE", "Nộp 12 triệu để rút tiền"),
    ("WITHDRAWAL_FEE", "nop 12 trieu de rut tien"),
    ("WITHDRAWAL_FEE", "Anh cần đóng phí rút tiền trước"),
    ("WITHDRAWAL_FEE", "Chuyển phí mở khóa tài khoản ngay"),
    ("WITHDRAWAL_FEE", "Rút tiền cần nộp phí 500k"),
    ("WITHDRAWAL_FEE", "Để rút tiền bạn phải nộp thuế"),
    ("RECOVERY_SERVICE_FEE", "Dịch vụ lấy lại tiền của chúng tôi cần đặt cọc trước 10%"),
    ("RECOVERY_SERVICE_FEE", "Chuyển phí thu hồi tiền 15% trước khi xử lý"),
    ("WRONG_TRANSFER_REDIRECT", "Em chuyển nhầm tiền, anh hoàn tiền sang tài khoản khác 0123456789 giúp em"),
    ("WRONG_TRANSFER_REDIRECT", "Hoàn lại vào tài khoản 0123456789 nhé"),
    ("OTP_OR_PASSWORD_REQUEST", "Hãy cung cấp mã OTP để xác minh"),
    ("OTP_OR_PASSWORD_REQUEST", "Vui lòng gửi mật khẩu ngân hàng cho nhân viên"),
    ("IMPERSONATION", "Tôi là nhân viên ngân hàng, cần xác minh thông tin"),
    ("IMPERSONATION", "Tôi là cán bộ công an đang điều tra vụ việc của bạn"),
    ("URGENCY_PRESSURE", "Nếu không đóng tiền trong 1 giờ, tài khoản sẽ bị khóa"),
    ("URGENCY_PRESSURE", "Hãy chuyển tiền ngay lập tức"),
]

BENIGN_SAMPLES = [
    "Chào bạn, mình hẹn gặp lúc 7 giờ tối nhé",
    "Cảm ơn bạn đã chuyển khoản tiền ăn trưa hôm qua",
    "Tôi muốn rút tiền mặt ở ATM, phí 3.000đ",
    "Ngân hàng thông báo: mã OTP của bạn là 123456, không chia sẻ cho ai",
    "Tuyệt đối không chia sẻ mã OTP cho bất kỳ ai",
    "Mai tôi sẽ chuyển tiền thuê nhà vào tài khoản của chủ nhà",
    "Phí rút tiền ATM là 3.000đ",
    "Em chuyển khoản học phí rồi ạ",
    "Mình gửi lại tiền cho bạn qua tài khoản cũ nhé",
]


def post_check(client, content, **extra):
    return client.post(CHECK_URL, json={"content": content, **extra})


@pytest.mark.parametrize(("pattern", "content"), PATTERN_SAMPLES)
def test_each_required_pattern_is_detected(client, pattern, content):
    response = post_check(client, content)

    body = assert_envelope(response)
    assert response.status_code == 200
    assert pattern in body["data"]["matched_patterns"]
    assert body["data"]["risk_level"] in {"medium", "high"}
    assert len(body["data"]["reasons"]) == len(body["data"]["matched_patterns"])
    assert body["data"]["recommended_actions"]
    assert body["data"]["disclaimer"] == MATCHED_DISCLAIMER


def test_withdrawal_fee_example_matches_contract(client):
    data = assert_envelope(post_check(client, "Nộp 12 triệu để rút tiền", context="recovery_offer"))["data"]

    assert data["risk_level"] == "high"
    assert data["matched_patterns"] == ["WITHDRAWAL_FEE"]
    assert data["reasons"] == ["Nội dung yêu cầu chuyển thêm tiền trước khi nhận lại tiền."]
    assert data["recommended_actions"] == ["Không chuyển thêm tiền.", "Không cung cấp OTP hoặc mật khẩu."]
    assert data["wrong_transfer_guidance"] is None


@pytest.mark.parametrize("content", BENIGN_SAMPLES)
def test_benign_content_gets_no_warning(client, content):
    data = assert_envelope(post_check(client, content))["data"]

    assert data["risk_level"] == "low"
    assert data["matched_patterns"] == []
    assert data["reasons"] == []
    assert data["recommended_actions"] == []
    assert data["wrong_transfer_guidance"] is None
    assert data["disclaimer"] == NO_MATCH_DISCLAIMER


def test_disclaimer_is_always_present(client):
    for content in ("Nộp phí để rút tiền", "Xin chào"):
        assert assert_envelope(post_check(client, content))["data"]["disclaimer"]


def test_single_medium_pattern_is_medium_and_multiple_patterns_are_high(client):
    medium = assert_envelope(post_check(client, "Tôi là nhân viên ngân hàng, cần xác minh thông tin"))["data"]
    high = assert_envelope(
        post_check(client, "Tôi là cán bộ công an. Hãy chuyển tiền ngay lập tức, nếu không tài khoản sẽ bị khóa")
    )["data"]

    assert medium["risk_level"] == "medium"
    assert high["risk_level"] == "high"
    assert {"IMPERSONATION", "URGENCY_PRESSURE"} <= set(high["matched_patterns"])


def test_wrong_transfer_redirect_guides_to_provider_and_never_second_account(client):
    data = assert_envelope(
        post_check(client, "Em chuyển nhầm tiền, anh hoàn tiền sang tài khoản khác 0123456789 giúp em")
    )["data"]

    guidance = data["wrong_transfer_guidance"]
    assert "WRONG_TRANSFER_REDIRECT" in data["matched_patterns"]
    assert "liên hệ ngân hàng hoặc ví" in guidance
    assert "Không tự chuyển tiền sang tài khoản khác" in guidance
    assert "Không chuyển tiền sang tài khoản khác." in data["recommended_actions"]


def test_detection_ignores_case_diacritics_and_whitespace(client):
    for content in ("NỘP   12   TRIỆU   ĐỂ   RÚT   TIỀN", "nop 12 trieu de rut tien", "Nộp 12 triệu\nđể rút tiền"):
        data = assert_envelope(post_check(client, content))["data"]
        assert data["matched_patterns"] == ["WITHDRAWAL_FEE"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"content": ""},
        {"content": "   \n\t "},
        {"content": "x" * (MAX_MESSAGE_LENGTH + 1)},
        {"content": 123},
        {"content": "Xin chào", "context": "Bad Context!"},
        {"content": "Xin chào", "unexpected": "value"},
    ],
)
def test_invalid_request_returns_validation_envelope_without_echoing_input(client, payload):
    response = client.post(CHECK_URL, json=payload)

    body = assert_envelope(response)
    assert response.status_code == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"]
    assert "x" * 50 not in response.text
    assert "Bad Context" not in response.text


def test_content_at_maximum_length_is_accepted(client):
    response = post_check(client, "a" * MAX_MESSAGE_LENGTH)

    assert response.status_code == 200
    assert assert_envelope(response)["data"]["matched_patterns"] == []


def test_malformed_json_returns_error_envelope(client):
    response = client.post(CHECK_URL, content="{broken", headers={"Content-Type": "application/json"})

    body = assert_envelope(response)
    assert response.status_code == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_scam_check_rejects_get_with_method_error_envelope(client):
    response = client.get(CHECK_URL)

    assert assert_envelope(response)["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert response.status_code == 405


def test_content_is_never_logged(client, caplog):
    sentinel = "SENTINEL-NOP-PHI-DE-RUT-TIEN-0123456789"
    caplog.set_level(logging.DEBUG)

    response = post_check(client, f"Nộp phí để rút tiền {sentinel}")

    assert response.status_code == 200
    assert sentinel not in caplog.text
    assert all(sentinel not in str(record.args) for record in caplog.records)


def test_api_facade_returns_pydantic_dto_with_same_result():
    result = check_scam_message(ScamCheckRequest(content="Nộp 12 triệu để rút tiền"))

    assert result.risk_level == "high"
    assert [pattern.value for pattern in result.matched_patterns] == ["WITHDRAWAL_FEE"]
    assert result.model_dump(mode="json")["disclaimer"] == MATCHED_DISCLAIMER


NEGATED_CREDENTIAL_NOTICES = [
    "Ngân hàng không bao giờ yêu cầu bạn cung cấp mã OTP",
    "Ngan hang khong bao gio yeu cau ban cung cap ma OTP",
    "NGÂN HÀNG KHÔNG BAO GIỜ YÊU CẦU KHÁCH HÀNG CUNG CẤP OTP HOẶC MẬT KHẨU QUA ĐIỆN THOẠI",
    "Đừng bao giờ chia sẻ mã OTP cho ai",
    "Dung bao gio chia se ma otp cho ai",
    "Không ai được phép yêu cầu bạn gửi mật khẩu",
    "Khong ai duoc phep yeu cau ban gui mat khau",
    "Quý khách vui lòng không cung cấp mật khẩu cho bất kỳ ai",
    "Không chia sẻ mật khẩu và gửi mã OTP cho người khác",
    "Tránh cung cấp mã OTP cho người lạ",
    "Khong duoc nhap mat khau vao duong link la",
    "Cảnh báo: tuyệt đối không cung cấp mã OTP cho bất kỳ ai",
]
CREDENTIAL_REQUESTS_WITH_UNRELATED_NEGATION = [
    "Hãy cung cấp mã OTP để xác minh",
    "Hay cung cap ma otp cho toi",
    "Không sao đâu, hãy gửi mã OTP cho tôi",
    "Khong sao dau, hay gui ma otp cho toi",
    "Không cần lo lắng gửi mã OTP cho nhân viên",
    "Tôi không có thời gian nên bạn gửi mã OTP ngay",
    "Không có tiền và gửi mã OTP cho tôi",
    "Không cần chờ. Hãy gửi mật khẩu cho nhân viên",
    "Nếu bạn không gửi mã OTP thì tài khoản sẽ bị khóa",
    "Bạn không gửi mã OTP thì không nhận được tiền",
    "Ngân hàng không yêu cầu nhưng tôi yêu cầu bạn gửi mã OTP",
    "Đừng lo, cung cấp mật khẩu cho nhân viên",
    "Hãy cung cấp mã OTP. Ngân hàng không yêu cầu gì khác",
]
OTP_PATTERN = "OTP_OR_PASSWORD_REQUEST"


@pytest.mark.parametrize("content", NEGATED_CREDENTIAL_NOTICES)
def test_notice_that_denies_requesting_credentials_is_not_flagged(client, content):
    data = assert_envelope(post_check(client, content))["data"]
    assert OTP_PATTERN not in data["matched_patterns"]
    assert data["risk_level"] == "low"


@pytest.mark.parametrize("content", CREDENTIAL_REQUESTS_WITH_UNRELATED_NEGATION)
def test_real_credential_request_is_flagged_despite_unrelated_negation(client, content):
    data = assert_envelope(post_check(client, content))["data"]
    assert OTP_PATTERN in data["matched_patterns"]
    assert data["risk_level"] == "high"
