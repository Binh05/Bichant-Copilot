import logging

import pytest
from giovang_agent.checker import UNREAD_IMAGE_ADVICE
from giovang_agent.knowledge import BY_ID

from app.features.safety.service import MAX_IMAGE_BYTES
from app.features.safety.tests.support import (
    API_PREFIX,
    RESULT_KEYS,
    answer_with,
    assert_envelope,
    fallback_warnings,
    image_bytes,
)

IMAGE_URL = f"{API_PREFIX}/scam-checks/image"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
IMAGE_TEXT = "Chị cần nộp 12 triệu để rút tiền về tài khoản"
IMAGE_ADVICE = "Bạn đừng nộp thêm tiền. Hãy gọi ngân hàng qua số in trên thẻ."


def post_image(client, data: bytes, content_type: str = "image/png", field: str = "file"):
    return client.post(IMAGE_URL, files={field: ("shot.png", data, content_type)})


def error_of(response) -> str:
    return assert_envelope(response)["error"]["code"]


def test_screenshot_is_checked_by_the_model_with_the_message_result_shape(client, monkeypatch, caplog):
    fake = answer_with(
        monkeypatch,
        {
            "risk": "high",
            "categories": ["withdrawal_fee"],
            "signals": ["asks_fee_before_payout"],
            "advice": IMAGE_ADVICE,
            "advice_ids": ["K-31"],
            "text_in_image": IMAGE_TEXT,
        },
    )
    caplog.set_level(logging.DEBUG)

    response = post_image(client, image_bytes())

    data = assert_envelope(response)["data"]
    assert response.status_code == 200
    assert set(data) == RESULT_KEYS
    assert data["checked_by"] == "ai"
    assert data["risk_level"] == "high"
    assert data["matched_patterns"] == ["WITHDRAWAL_FEE"]
    assert BY_ID["K-31"].text in data["advice"]
    assert data["advice"] != IMAGE_ADVICE
    assert data["sources"]
    assert fake.calls == 1
    assert any("image" in block for block in fake.last_request.messages[0]["content"])
    assert fallback_warnings(caplog) == []
    assert IMAGE_TEXT not in caplog.text


def test_jpeg_screenshot_is_accepted(client, monkeypatch):
    answer_with(monkeypatch, {"risk": "low", "advice": IMAGE_ADVICE, "advice_ids": ["K-32"]})

    response = post_image(client, image_bytes("JPEG"), "image/jpeg")

    assert response.status_code == 200
    assert assert_envelope(response)["data"]["checked_by"] == "ai"


def test_screenshot_without_a_model_is_never_reported_safe(client, caplog):
    caplog.set_level(logging.WARNING)

    response = post_image(client, image_bytes())

    data = assert_envelope(response)["data"]
    assert response.status_code == 200
    assert data["checked_by"] == "rules"
    assert data["risk_level"] == "medium"
    assert data["advice"] == UNREAD_IMAGE_ADVICE
    assert len(fallback_warnings(caplog)) == 1


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (b"GIF89a" + b"\x00" * 64, "image/png"),
        (b"plain text pretending to be an image", "image/jpeg"),
        (b"", "image/png"),
    ],
    ids=["gif", "text", "empty"],
)
def test_wrong_magic_bytes_return_415(client, monkeypatch, data, content_type):
    fake = answer_with(monkeypatch)

    response = post_image(client, data, content_type)

    assert response.status_code == 415
    assert error_of(response) == "UNSUPPORTED_MEDIA_TYPE"
    assert fake.calls == 0


def test_broken_image_with_a_valid_signature_returns_415(client, monkeypatch):
    fake = answer_with(monkeypatch)

    response = post_image(client, PNG_SIGNATURE + b"\x00" * 256)

    assert response.status_code == 415
    assert error_of(response) == "UNSUPPORTED_MEDIA_TYPE"
    assert fake.calls == 0


def test_image_over_five_mebibytes_returns_413(client, monkeypatch):
    fake = answer_with(monkeypatch)

    response = post_image(client, PNG_SIGNATURE + b"\x00" * MAX_IMAGE_BYTES)

    assert response.status_code == 413
    assert error_of(response) == "FILE_TOO_LARGE"
    assert fake.calls == 0


@pytest.mark.parametrize(
    "send",
    [
        lambda client: client.post(IMAGE_URL, files={"other": ("shot.png", image_bytes(), "image/png")}),
        lambda client: client.post(IMAGE_URL, data={"file": "not-a-file"}),
        lambda client: client.post(IMAGE_URL, json={"file": "not-a-file"}),
        lambda client: client.post(IMAGE_URL),
    ],
    ids=["other_field", "text_field", "json_body", "no_body"],
)
def test_missing_file_field_returns_validation_envelope(client, send):
    response = send(client)

    body = assert_envelope(response)
    assert response.status_code == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "not-a-file" not in response.text


def test_image_check_rejects_get_with_method_error_envelope(client):
    response = client.get(IMAGE_URL)

    assert response.status_code == 405
    assert error_of(response) == "METHOD_NOT_ALLOWED"
