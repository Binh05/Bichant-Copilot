import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import RateLimiter, RateLimitPolicy
from app.features.safety.tests.support import (
    API_PREFIX,
    assert_envelope,
    build_safety_app,
    image_bytes,
)

CHECKLIST_URL = f"{API_PREFIX}/emergency-checklist"
SCAM_CHECK_URL = f"{API_PREFIX}/scam-checks/message"
SCAM_IMAGE_URL = f"{API_PREFIX}/scam-checks/image"
BURST = 2


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def limited_client(monkeypatch, clock):
    policy = RateLimitPolicy(per_minute=60, burst=BURST)
    monkeypatch.setattr("app.core.rate_limit.public_policy", lambda: policy)
    with TestClient(build_safety_app(RateLimiter(clock)), raise_server_exceptions=False) as test_client:
        yield test_client


def exhaust(client, send):
    for _ in range(BURST):
        assert send(client).status_code == 200


def get_checklist(client):
    return client.get(CHECKLIST_URL)


def post_scam_check(client):
    return client.post(SCAM_CHECK_URL, json={"content": "Xin chào"})


def post_scam_image(client):
    return client.post(SCAM_IMAGE_URL, files={"file": ("shot.png", image_bytes(), "image/png")})


@pytest.mark.parametrize(
    "send",
    [get_checklist, post_scam_check, post_scam_image],
    ids=["checklist", "scam_check", "scam_image"],
)
def test_route_returns_429_envelope_with_retry_after_when_limit_is_exceeded(limited_client, send):
    exhaust(limited_client, send)
    response = send(limited_client)
    body = assert_envelope(response)
    assert response.status_code == 429
    assert body["error"]["code"] == "RATE_LIMITED"
    assert response.headers["Retry-After"] == "1"
    assert body["error"]["details"] == []


def test_checklist_and_scam_check_use_distinct_buckets(limited_client):
    exhaust(limited_client, post_scam_check)
    assert post_scam_check(limited_client).status_code == 429
    assert get_checklist(limited_client).status_code == 200
    assert get_checklist(limited_client).status_code == 200
    assert get_checklist(limited_client).status_code == 429


def test_image_check_has_its_own_bucket(limited_client):
    exhaust(limited_client, post_scam_image)
    assert post_scam_image(limited_client).status_code == 429
    exhaust(limited_client, post_scam_check)
    assert post_scam_check(limited_client).status_code == 429


def test_image_limit_is_checked_before_file_validation(limited_client):
    exhaust(limited_client, post_scam_image)
    response = limited_client.post(SCAM_IMAGE_URL, files={"other": ("shot.png", b"x", "image/png")})
    assert assert_envelope(response)["error"]["code"] == "RATE_LIMITED"
    assert response.status_code == 429


def test_limit_is_checked_before_request_validation(limited_client):
    exhaust(limited_client, post_scam_check)
    response = limited_client.post(SCAM_CHECK_URL, json={"content": ""})
    assert assert_envelope(response)["error"]["code"] == "RATE_LIMITED"
    assert response.status_code == 429


def test_requests_are_allowed_again_after_the_bucket_refills(limited_client, clock):
    exhaust(limited_client, get_checklist)
    assert get_checklist(limited_client).status_code == 429
    clock.now += 1
    assert get_checklist(limited_client).status_code == 200


def test_rate_limit_error_does_not_echo_request_content(limited_client):
    exhaust(limited_client, post_scam_check)
    sentinel = "SENTINEL-0123456789"
    response = limited_client.post(SCAM_CHECK_URL, json={"content": f"Nộp phí rút tiền {sentinel}"})
    assert response.status_code == 429
    assert sentinel not in response.text
