import json
import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import RateLimiter, RateLimitPolicy
from app.core.security import sign_token
from app.features.risk_registry.application.appeal_reference import (
    APPEAL_REFERENCE_PREFIX,
    APPEAL_REFERENCE_PURPOSE,
)
from app.features.risk_registry.domain.records import AppealStatus, FlagStatus
from app.features.risk_registry.tests.fakes import World, build_world
from app.features.risk_registry.tests.support import (
    API_PREFIX,
    approved_account_world,
    assert_envelope,
    build_app,
    build_client,
    build_test_settings,
    error_code,
    reference_for,
    seed_flag,
    submit_appeal,
)

RECEIPT_PATTERN = re.compile(r"GV-APL-[A-Z0-9]{6,12}")
STATEMENT = "Tôi là chủ tài khoản và đề nghị xem xét lại cảnh báo."


def client_for(world: World, limiter: RateLimiter | None = None):
    return build_client(world, build_test_settings(), limiter)


def test_valid_appeal_creates_open_record_and_hides_internal_data() -> None:
    world, entity_id, flag = approved_account_world()
    response = submit_appeal(client_for(world), reference_for(world, flag))
    body = assert_envelope(response)
    assert response.status_code == 201
    assert set(body["data"]) == {"appeal_id", "receipt", "status", "created_at"}
    assert RECEIPT_PATTERN.fullmatch(body["data"]["receipt"])
    assert body["data"]["status"] == "open"
    serialized = json.dumps(body)
    assert str(flag.id) not in serialized and str(entity_id) not in serialized
    stored = next(iter(world.store.state.appeals.values()))
    assert stored.contact_email == "owner@example.com"
    assert stored.statement == STATEMENT
    assert stored.risk_flag_id == flag.id
    assert stored.status is AppealStatus.OPEN


def test_appeal_for_revoked_flag_that_was_public_is_accepted() -> None:
    world, entity_id, _ = approved_account_world()
    revoked = seed_flag(world, entity_id, status=FlagStatus.REVOKED)
    assert submit_appeal(client_for(world), reference_for(world, revoked)).status_code == 201


@pytest.mark.parametrize("status", [FlagStatus.PENDING, FlagStatus.REJECTED])
def test_appeal_for_never_public_flag_is_rejected(status: FlagStatus) -> None:
    world, entity_id, _ = approved_account_world()
    hidden = seed_flag(world, entity_id, status=status)
    response = submit_appeal(client_for(world), reference_for(world, hidden))
    assert response.status_code == 422 and error_code(response) == "APPEAL_REFERENCE_INVALID"
    assert world.store.state.appeals == {}


def test_reference_for_unknown_flag_is_rejected() -> None:
    world, _, flag = approved_account_world()
    reference = reference_for(world, flag)
    world.store.state.flags.clear()
    response = submit_appeal(client_for(world), reference)
    assert response.status_code == 422 and error_code(response) == "APPEAL_REFERENCE_INVALID"


def test_tampered_reference_is_rejected() -> None:
    world, _, flag = approved_account_world()
    reference = reference_for(world, flag)
    payload, signature = reference.removeprefix(APPEAL_REFERENCE_PREFIX).split(".")
    forged_signature = APPEAL_REFERENCE_PREFIX + payload + "." + ("A" if signature[0] != "A" else "B") + signature[1:]
    forged_payload = APPEAL_REFERENCE_PREFIX + payload[:-2] + ("AA" if not payload.endswith("AA") else "BB") + "." + signature
    for candidate in (forged_signature, forged_payload, reference + "x", reference[:-4], "gv_appeal_ref_", "garbage", "x" * 2000):
        response = submit_appeal(client_for(world), candidate, key="appeal-key-tamper")
        assert response.status_code in {422}, candidate[:30]
        assert error_code(response) in {"APPEAL_REFERENCE_INVALID", "VALIDATION_ERROR"}
    assert world.store.state.appeals == {}


def test_reference_with_wrong_purpose_or_missing_prefix_is_rejected() -> None:
    world, _, flag = approved_account_world()
    now = world.clock().timestamp()
    foreign = sign_token("other-purpose", {"f": str(flag.id)}, ttl_seconds=600, now=now)
    extra_claims = sign_token(APPEAL_REFERENCE_PURPOSE, {"f": str(flag.id), "email": "a@b.co"}, ttl_seconds=600, now=now)
    not_a_uuid = sign_token(APPEAL_REFERENCE_PURPOSE, {"f": "not-a-uuid"}, ttl_seconds=600, now=now)
    cases = {
        "wrong-purpose": APPEAL_REFERENCE_PREFIX + foreign,
        "extra-claims": APPEAL_REFERENCE_PREFIX + extra_claims,
        "not-uuid": APPEAL_REFERENCE_PREFIX + not_a_uuid,
        "no-prefix": reference_for(world, flag).removeprefix(APPEAL_REFERENCE_PREFIX),
    }
    for name, reference in cases.items():
        response = submit_appeal(client_for(world), reference, key=f"appeal-key-{name}")
        assert response.status_code == 422 and error_code(response) == "APPEAL_REFERENCE_INVALID", name
    assert world.store.state.appeals == {}


def test_expired_reference_is_rejected() -> None:
    world, _, flag = approved_account_world()
    reference = reference_for(world, flag)
    world.clock.advance(timedelta(days=30, seconds=1))
    seed_flag(world, flag.entity_id)
    response = submit_appeal(client_for(world), reference)
    assert response.status_code == 422 and error_code(response) == "APPEAL_REFERENCE_INVALID"
    assert world.store.state.appeals == {}


@pytest.mark.parametrize(
    ("email", "statement", "field"),
    [
        ("not-an-email", STATEMENT, "contact_email"),
        ("a@b", STATEMENT, "contact_email"),
        ("x" * 250 + "@example.com", STATEMENT, "contact_email"),
        ("owner@example.com", "quá ngắn", "statement"),
        ("owner@example.com", " " * 30, "statement"),
        ("owner@example.com", "a" * 5001, "statement"),
    ],
)
def test_appeal_validation_failures(email: str, statement: str, field: str) -> None:
    world, _, flag = approved_account_world()
    response = submit_appeal(client_for(world), reference_for(world, flag), email=email, statement=statement)
    body = assert_envelope(response)
    assert response.status_code == 422 and body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"][0]["field"] == field
    assert email not in response.text or len(email) < 8
    assert world.store.state.appeals == {}


def test_appeal_request_schema_rejects_unknown_and_missing_fields() -> None:
    world, _, flag = approved_account_world()
    client = client_for(world)
    base = {"appeal_reference": reference_for(world, flag), "contact_email": "a@b.co", "statement": STATEMENT}
    for payload in (
        {key: value for key, value in base.items() if key != "statement"},
        {**base, "risk_flag_id": str(flag.id)},
        {**base, "contact_email": ""},
    ):
        response = client.post(f"{API_PREFIX}/appeals", json=payload, headers={"Idempotency-Key": "appeal-key-schema"})
        assert response.status_code == 422 and error_code(response) == "VALIDATION_ERROR"


def test_idempotency_key_is_required_and_validated() -> None:
    world, _, flag = approved_account_world()
    client = client_for(world)
    reference = reference_for(world, flag)
    missing = submit_appeal(client, reference, key=None)
    assert missing.status_code == 400 and error_code(missing) == "INVALID_REQUEST"
    malformed = submit_appeal(client, reference, key="short")
    assert malformed.status_code == 400 and error_code(malformed) == "INVALID_REQUEST"
    assert world.store.state.appeals == {}


def test_same_key_and_request_replays_original_response_without_second_record() -> None:
    world, _, flag = approved_account_world()
    client = client_for(world)
    reference = reference_for(world, flag)
    first = submit_appeal(client, reference)
    second = submit_appeal(client, reference)
    assert first.status_code == second.status_code == 201
    assert assert_envelope(first)["data"] == assert_envelope(second)["data"]
    assert len(world.store.state.appeals) == 1


def test_replay_wins_over_later_reference_expiry() -> None:
    world, _, flag = approved_account_world()
    client = client_for(world)
    reference = reference_for(world, flag)
    first = submit_appeal(client, reference)
    world.clock.advance(timedelta(days=31))
    second = submit_appeal(client, reference)
    assert second.status_code == 201
    assert assert_envelope(first)["data"] == assert_envelope(second)["data"]


def test_replay_normalizes_equivalent_bodies() -> None:
    world, _, flag = approved_account_world()
    client = client_for(world)
    reference = reference_for(world, flag)
    first = submit_appeal(client, reference, email="Owner@Example.com", statement=STATEMENT)
    second = submit_appeal(client, reference, email=" owner@example.com ", statement=f"  {STATEMENT}  ")
    assert assert_envelope(first)["data"] == assert_envelope(second)["data"]
    assert len(world.store.state.appeals) == 1


def test_same_key_with_different_body_conflicts() -> None:
    world, _, flag = approved_account_world()
    client = client_for(world)
    reference = reference_for(world, flag)
    assert submit_appeal(client, reference).status_code == 201
    other = submit_appeal(client, reference, statement=STATEMENT + " Bổ sung thêm thông tin.")
    assert other.status_code == 409 and error_code(other) == "IDEMPOTENCY_KEY_REUSED"
    assert len(world.store.state.appeals) == 1


def test_different_keys_create_separate_appeals_with_distinct_receipts() -> None:
    world, _, flag = approved_account_world()
    client = client_for(world)
    reference = reference_for(world, flag)
    first = assert_envelope(submit_appeal(client, reference, key="appeal-key-0001"))["data"]
    second = assert_envelope(submit_appeal(client, reference, key="appeal-key-0002"))["data"]
    assert first["receipt"] != second["receipt"]
    assert len(world.store.state.appeals) == 2


def test_idempotency_record_never_stores_email_statement_or_reference() -> None:
    world, _, flag = approved_account_world()
    reference = reference_for(world, flag)
    submit_appeal(client_for(world), reference)
    stored = json.dumps(
        [[request_hash.hex(), status, body] for request_hash, status, body in world.store.state.idempotency.values()]
    )
    assert "owner@example.com" not in stored.lower()
    assert "chủ tài khoản" not in stored
    assert reference not in stored


def test_public_appeal_has_no_get_endpoint_and_uses_envelope_for_wrong_method() -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    for method in ("get", "put", "delete"):
        response = getattr(client, method)(f"{API_PREFIX}/appeals")
        assert response.status_code == 405 and error_code(response) == "METHOD_NOT_ALLOWED"
    assert client.get(f"{API_PREFIX}/appeals/{world.clock.current.timestamp()}").status_code == 404


def test_public_appeal_is_rate_limited_by_the_core_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import rate_limit

    monkeypatch.setattr(rate_limit, "public_policy", lambda: RateLimitPolicy(per_minute=60, burst=1))
    world, _, flag = approved_account_world()
    client = client_for(world, RateLimiter())
    reference = reference_for(world, flag)
    assert submit_appeal(client, reference).status_code == 201
    limited = submit_appeal(client, reference)
    assert limited.status_code == 429 and error_code(limited) == "RATE_LIMITED"
    assert "Retry-After" in limited.headers


def test_public_appeal_is_rate_limited_per_reference_across_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import rate_limit
    from app.features.risk_registry.web import dependencies

    policy = RateLimitPolicy(per_minute=60, burst=1)
    monkeypatch.setattr(rate_limit, "public_policy", lambda: policy)
    monkeypatch.setattr(dependencies, "public_policy", lambda: policy)
    world, entity_id, flag = approved_account_world()
    other_flag = seed_flag(world, entity_id)
    limiter = RateLimiter()
    first_client = TestClient(build_app(world, build_test_settings(), limiter), client=("10.0.0.1", 50000))
    second_client = TestClient(build_app(world, build_test_settings(), limiter), client=("10.0.0.2", 50000))
    third_client = TestClient(build_app(world, build_test_settings(), limiter), client=("10.0.0.3", 50000))
    reference = reference_for(world, flag)

    assert submit_appeal(first_client, reference).status_code == 201
    limited = submit_appeal(second_client, reference, key="appeal-key-0002")
    assert limited.status_code == 429 and error_code(limited) == "RATE_LIMITED"
    assert "Retry-After" in limited.headers
    assert reference not in limited.text
    assert len(world.store.state.appeals) == 1
    other = submit_appeal(third_client, reference_for(world, other_flag), key="appeal-key-0003")
    assert other.status_code == 201


def test_appeal_content_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    world, _, flag = approved_account_world()
    with caplog.at_level("DEBUG"):
        submit_appeal(client_for(world), reference_for(world, flag))
        submit_appeal(client_for(world), "gv_appeal_ref_tampered", key="appeal-key-log")
    assert "owner@example.com" not in caplog.text.lower()
    assert "chủ tài khoản" not in caplog.text
    assert "tampered" not in caplog.text


def test_world_without_flags_rejects_any_reference() -> None:
    world = build_world()
    reference = APPEAL_REFERENCE_PREFIX + sign_token(
        APPEAL_REFERENCE_PURPOSE,
        {"f": "00000000-0000-0000-0000-000000000001"},
        ttl_seconds=600,
        now=world.clock().timestamp(),
    )
    response = submit_appeal(client_for(world), reference)
    assert response.status_code == 422 and error_code(response) == "APPEAL_REFERENCE_INVALID"
