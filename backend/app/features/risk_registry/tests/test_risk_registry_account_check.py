import json
from datetime import timedelta

import pytest

from app.core.rate_limit import RateLimiter, RateLimitPolicy
from app.core.security import (
    CredentialRegistry,
    Principal,
    entity_fingerprint,
    get_credential_registry,
    verify_token,
)
from app.features.risk_registry.application.appeal_reference import (
    APPEAL_REFERENCE_PREFIX,
    APPEAL_REFERENCE_PURPOSE,
)
from app.features.risk_registry.domain.records import FlagStatus, RiskLevel
from app.features.risk_registry.tests.fakes import World, build_world
from app.features.risk_registry.tests.support import (
    ACCOUNT_NUMBER,
    BANK_CODE,
    NORMALIZED_ACCOUNT,
    OTHER_PARTNER_KEY,
    PARTNER_KEY,
    PUBLIC_CHECK_KEYS,
    approved_account_world,
    assert_envelope,
    build_client,
    build_test_settings,
    check_account,
    error_code,
    seed_flag,
)


def client_for(world: World, limiter: RateLimiter | None = None):
    return build_client(world, build_test_settings(), limiter)


def data_of(response) -> dict:
    assert response.status_code == 200, response.text
    return assert_envelope(response)["data"]


def test_no_match_before_any_flag_exists() -> None:
    world = build_world()
    world.support.register_account(NORMALIZED_ACCOUNT)
    data = data_of(check_account(client_for(world)))
    assert set(data) == PUBLIC_CHECK_KEYS
    assert data["match"] is False
    assert data["decision"] == "no_match"
    assert data["risk_level"] == "unknown"
    assert data["reason_codes"] == []
    assert data["appeal_reference"] is None
    assert "an toàn" in data["disclaimer"]


def test_unknown_account_is_no_match() -> None:
    data = data_of(check_account(client_for(build_world()), "111122223333", "ACB"))
    assert data["decision"] == "no_match"


@pytest.mark.parametrize("status", [FlagStatus.PENDING, FlagStatus.REJECTED, FlagStatus.REVOKED])
def test_non_approved_flags_never_warn(status: FlagStatus) -> None:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    seed_flag(world, entity_id, status=status)
    assert data_of(check_account(client_for(world)))["decision"] == "no_match"


def test_approval_turns_the_exact_account_into_a_warning_only() -> None:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    client = client_for(world)
    assert data_of(check_account(client))["decision"] == "no_match"
    seed_flag(world, entity_id)
    data = data_of(check_account(client))
    assert data["match"] is True
    assert data["decision"] == "warn"
    assert data["risk_level"] == "high"
    assert data["reason_codes"] == ["MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"]
    assert data["appeal_reference"].startswith(APPEAL_REFERENCE_PREFIX)
    assert data["checked_at"] == "2026-11-29T07:00:00Z"
    other_account = data_of(check_account(client, "970412345679", BANK_CODE))
    other_bank = data_of(check_account(client, ACCOUNT_NUMBER, "ACB"))
    assert other_account["decision"] == other_bank["decision"] == "no_match"


def test_equivalent_spellings_resolve_to_the_same_fingerprint() -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    for number, bank in (("9704 1234 5678", "vcb"), (" 9704-1234-5678 ", " VCB "), ("９７０４１２３４５６７８", "ｖｃｂ")):
        assert data_of(check_account(client, number, bank))["decision"] == "warn"
    assert set(world.support.lookups) == {entity_fingerprint(NORMALIZED_ACCOUNT)}


def test_warning_public_payload_has_no_internal_or_victim_data() -> None:
    world, entity_id, flag = approved_account_world()
    response = check_account(client_for(world))
    body = assert_envelope(response)
    serialized = json.dumps(body, ensure_ascii=False)
    assert set(body["data"]) == PUBLIC_CHECK_KEYS
    for forbidden in (str(flag.id), str(entity_id), ACCOUNT_NUMBER, "staff-demo", "supporting", "review_note"):
        assert forbidden not in serialized
    assert "safe" not in {body["data"]["risk_level"], body["data"]["decision"]}
    assert response.headers["Cache-Control"] == "no-store"


def test_appeal_reference_is_signed_purpose_scoped_and_carries_only_flag_and_expiry() -> None:
    world, _, flag = approved_account_world()
    reference = data_of(check_account(client_for(world)))["appeal_reference"]
    token = reference.removeprefix(APPEAL_REFERENCE_PREFIX)
    claims = verify_token(APPEAL_REFERENCE_PURPOSE, token, now=world.clock().timestamp())
    assert claims == {"f": str(flag.id)}
    assert verify_token("other-purpose", token, now=world.clock().timestamp()) is None
    expiry = verify_token(APPEAL_REFERENCE_PURPOSE, token, now=world.clock().timestamp() + 30 * 86400 + 1)
    assert expiry is None


def test_appeal_reference_lifetime_is_capped_at_thirty_days_and_by_flag_expiry() -> None:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    seed_flag(world, entity_id, expires_at_offset=None)
    token = data_of(check_account(client_for(world)))["appeal_reference"].removeprefix(APPEAL_REFERENCE_PREFIX)
    start = world.clock().timestamp()
    assert verify_token(APPEAL_REFERENCE_PURPOSE, token, now=start + 30 * 86400 - 1) is not None
    assert verify_token(APPEAL_REFERENCE_PURPOSE, token, now=start + 30 * 86400) is None

    short = build_world()
    short_entity = short.support.register_account(NORMALIZED_ACCOUNT)
    seed_flag(short, short_entity, expires_at_offset=timedelta(days=2))
    short_token = data_of(check_account(client_for(short)))["appeal_reference"].removeprefix(
        APPEAL_REFERENCE_PREFIX
    )
    assert verify_token(APPEAL_REFERENCE_PURPOSE, short_token, now=start + 2 * 86400 - 1) is not None
    assert verify_token(APPEAL_REFERENCE_PURPOSE, short_token, now=start + 2 * 86400) is None


def test_expired_flag_stops_warning() -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    assert data_of(check_account(client))["decision"] == "warn"
    world.clock.advance(timedelta(days=30, seconds=1))
    assert data_of(check_account(client))["decision"] == "no_match"


def test_zero_live_support_stops_warning_even_with_approved_flag() -> None:
    world, entity_id, _ = approved_account_world()
    client = client_for(world)
    world.support.set_support(entity_id, 0)
    assert data_of(check_account(client))["decision"] == "no_match"
    world.support.drop_entity(entity_id)
    assert data_of(check_account(client))["decision"] == "no_match"


def test_stored_support_count_is_not_trusted_over_live_support() -> None:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT, supporting=0)
    seed_flag(world, entity_id, supporting_case_count=9)
    assert data_of(check_account(client_for(world)))["decision"] == "no_match"


def test_reason_codes_are_filtered_to_the_public_list_and_live_support() -> None:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT, supporting=1, recipients=1)
    seed_flag(
        world,
        entity_id,
        reasons=("MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT", "RECENT_REPORTS", "VICTIM_NAME_MATCH"),
    )
    data = data_of(check_account(client_for(world)))
    assert data["decision"] == "warn"
    assert data["reason_codes"] == ["RECENT_REPORTS"]


def test_warning_with_no_publishable_reason_falls_back_to_approved_flag() -> None:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT, supporting=1, recipients=1)
    seed_flag(world, entity_id, reasons=("INTERNAL_NOTE",))
    assert data_of(check_account(client_for(world)))["reason_codes"] == ["APPROVED_RISK_FLAG"]


def test_latest_approved_flag_wins() -> None:
    world = build_world()
    entity_id = world.support.register_account(NORMALIZED_ACCOUNT)
    seed_flag(world, entity_id, risk_level=RiskLevel.LOW, approved_offset=timedelta(0))
    seed_flag(world, entity_id, risk_level=RiskLevel.MEDIUM, approved_offset=timedelta(hours=1))
    assert data_of(check_account(client_for(world)))["risk_level"] == "medium"


def test_check_writes_no_history() -> None:
    world, _, _ = approved_account_world()
    before = (dict(world.store.state.flags), dict(world.store.state.appeals), dict(world.store.state.idempotency))
    client = client_for(world)
    check_account(client)
    check_account(client, "111122223333", "ACB")
    after = (world.store.state.flags, world.store.state.appeals, world.store.state.idempotency)
    assert before == after


def test_partner_auth_and_scope_are_enforced() -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    missing = check_account(client, key=None)
    assert missing.status_code == 401 and error_code(missing) == "AUTHENTICATION_REQUIRED"
    wrong = check_account(client, key=OTHER_PARTNER_KEY)
    assert wrong.status_code == 401 and error_code(wrong) == "INVALID_CREDENTIAL"
    staff_style = client.post(
        "/api/v1/risk-checks/accounts",
        json={"account_number": ACCOUNT_NUMBER, "bank_code": BANK_CODE},
        headers={"Authorization": f"Bearer {PARTNER_KEY}"},
    )
    assert staff_style.status_code == 401
    assert world.support.lookups == []


def test_partner_without_check_scope_is_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    world, _, _ = approved_account_world()
    client = client_for(world)
    registry = CredentialRegistry([], [])
    principal = Principal(key_id="partner-demo", kind="partner", scopes=frozenset())
    monkeypatch.setattr(registry, "authenticate_partner", lambda presented: principal)
    client.app.dependency_overrides[get_credential_registry] = lambda: registry
    response = check_account(client)
    assert response.status_code == 403 and error_code(response) == "INSUFFICIENT_SCOPE"
    assert world.support.lookups == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"account_number": ACCOUNT_NUMBER},
        {"account_number": ACCOUNT_NUMBER, "bank_code": BANK_CODE, "fingerprint": "abc"},
        {"account_number": "", "bank_code": BANK_CODE},
        {"account_number": "x" * 65, "bank_code": BANK_CODE},
        {"account_number": 123456789, "bank_code": BANK_CODE},
        {"account_number": ACCOUNT_NUMBER, "bank_code": None},
    ],
)
def test_request_schema_validation_returns_envelope(payload: dict) -> None:
    world, _, _ = approved_account_world()
    response = client_for(world).post(
        "/api/v1/risk-checks/accounts", json=payload, headers={"X-API-Key": PARTNER_KEY}
    )
    assert response.status_code == 422 and error_code(response) == "VALIDATION_ERROR"
    assert world.support.lookups == []


@pytest.mark.parametrize(
    ("number", "bank", "field"),
    [
        ("123", "VCB", "account_number"),
        ("9704!1234", "VCB", "account_number"),
        ("970412345678", "V", "bank_code"),
        ("970412345678", "B" * 21, "bank_code"),
    ],
)
def test_normalization_failures_are_422_without_echoing_input(number: str, bank: str, field: str) -> None:
    world, _, _ = approved_account_world()
    response = check_account(client_for(world), number, bank)
    body = assert_envelope(response)
    assert response.status_code == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"][0]["field"] == field
    assert set(body["error"]["details"][0]) == {"field", "code", "message"}
    assert "9704!1234" not in response.text
    assert world.support.lookups == []


def test_wrong_method_and_non_json_use_envelope() -> None:
    client = client_for(build_world())
    assert error_code(client.get("/api/v1/risk-checks/accounts")) == "METHOD_NOT_ALLOWED"
    bad = client.post(
        "/api/v1/risk-checks/accounts",
        content=b"not-json",
        headers={"X-API-Key": PARTNER_KEY, "Content-Type": "application/json"},
    )
    assert bad.status_code == 422 and error_code(bad) == "VALIDATION_ERROR"


def test_partner_rate_limit_uses_core_limiter_with_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.features.risk_registry.web import dependencies

    monkeypatch.setattr(dependencies, "partner_policy", lambda: RateLimitPolicy(per_minute=60, burst=2))
    world, _, _ = approved_account_world()
    client = client_for(world)
    assert check_account(client).status_code == 200
    assert check_account(client).status_code == 200
    limited = check_account(client)
    assert limited.status_code == 429
    assert error_code(limited) == "RATE_LIMITED"
    assert "Retry-After" in limited.headers


def test_account_value_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    world, _, _ = approved_account_world()
    with caplog.at_level("DEBUG"):
        check_account(client_for(world))
        check_account(client_for(world), "111122223333", "ACB")
    assert ACCOUNT_NUMBER not in caplog.text
    assert "111122223333" not in caplog.text
