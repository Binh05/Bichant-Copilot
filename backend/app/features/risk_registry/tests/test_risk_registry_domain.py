from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.security import entity_fingerprint
from app.features.risk_registry.domain import appeal_policy, flag_policy
from app.features.risk_registry.domain.errors import (
    InvalidTransition,
    InvalidValue,
    Reason,
)
from app.features.risk_registry.domain.etag import etag_matches, format_etag
from app.features.risk_registry.domain.normalization import account_identity
from app.features.risk_registry.domain.reasons import (
    parse_reason_codes,
    public_reasons,
    unsupported_reasons,
)
from app.features.risk_registry.domain.records import (
    AppealStatus,
    FlagStatus,
    RiskLevel,
)
from app.features.risk_registry.domain.review_text import (
    normalize_email,
    normalize_note,
    normalize_reviewer,
    normalize_statement,
)

NOW = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)

CASEWORK_AGREEMENT_VECTORS = [
    ("9704 1234 5678", "vcb", "VCB:970412345678"),
    (" 9704-1234-5678 ", "VCB", "VCB:970412345678"),
    ("ab12 cd-34", "Acb", "ACB:AB12CD34"),
    ("９７０４１２３４５６７８", "ｖｃｂ", "VCB:970412345678"),
    ("970412345678", "mb_bank", "MB_BANK:970412345678"),
    ("a" * 32, "A1", "A1:" + "A" * 32),
    ("x" * 4, "B" * 20, "B" * 20 + ":XXXX"),
]


@pytest.mark.parametrize(("number", "bank", "expected"), CASEWORK_AGREEMENT_VECTORS)
def test_normalization_matches_casework_vectors(number: str, bank: str, expected: str) -> None:
    assert account_identity(number, bank).normalized == expected


def test_fingerprint_is_stable_across_equivalent_inputs() -> None:
    first = entity_fingerprint(account_identity("9704 1234 5678", "vcb").normalized)
    second = entity_fingerprint(account_identity("970412345678", "VCB").normalized)
    other_bank = entity_fingerprint(account_identity("970412345678", "ACB").normalized)
    assert first == second
    assert first != other_bank
    assert len(first) == 32


@pytest.mark.parametrize(
    ("number", "bank", "reason"),
    [
        ("123", "VCB", Reason.ACCOUNT_NUMBER_INVALID),
        ("1" * 33, "VCB", Reason.ACCOUNT_NUMBER_INVALID),
        ("9704!1234", "VCB", Reason.ACCOUNT_NUMBER_INVALID),
        (12345678, "VCB", Reason.ACCOUNT_NUMBER_INVALID),
        ("970412345678", "V", Reason.BANK_CODE_INVALID),
        ("970412345678", "B" * 21, Reason.BANK_CODE_INVALID),
        ("970412345678", "_VCB", Reason.BANK_CODE_INVALID),
        ("970412345678", "VC B", Reason.BANK_CODE_INVALID),
        ("970412345678", None, Reason.BANK_CODE_INVALID),
    ],
)
def test_normalization_rejects_invalid_input(number: object, bank: object, reason: Reason) -> None:
    with pytest.raises(InvalidValue) as raised:
        account_identity(number, bank)
    assert raised.value.reason is reason


def test_reason_codes_are_validated_deduplicated_and_ordered() -> None:
    assert parse_reason_codes(["SHARED_RECIPIENT_ACCOUNT", "MULTIPLE_REPORTS", "MULTIPLE_REPORTS"]) == (
        "MULTIPLE_REPORTS",
        "SHARED_RECIPIENT_ACCOUNT",
    )
    for bad in ([], ["safe"], ["MULTIPLE_REPORTS", "VICTIM_NAME"], [1], ["multiple_reports"]):
        with pytest.raises(InvalidValue):
            parse_reason_codes(bad)


def test_public_reasons_drop_claims_that_live_support_no_longer_backs() -> None:
    stored = ("MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT", "RECENT_REPORTS", "UNKNOWN_INTERNAL")
    assert public_reasons(stored, 3, 2) == ("MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT", "RECENT_REPORTS")
    assert public_reasons(stored, 1, 1) == ("RECENT_REPORTS",)
    assert public_reasons(("MULTIPLE_REPORTS",), 1, 1) == ("APPROVED_RISK_FLAG",)
    assert public_reasons(("INTERNAL_ONLY",), 5, 5) == ("APPROVED_RISK_FLAG",)
    assert unsupported_reasons(("MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"), 2, 1) == (
        "SHARED_RECIPIENT_ACCOUNT",
    )


def pending_flag(**overrides: object):
    values: dict[str, object] = {
        "flag_id": uuid4(),
        "entity_id": uuid4(),
        "risk_level": RiskLevel.HIGH,
        "reason_codes": ("MULTIPLE_REPORTS",),
        "supporting_case_count": 3,
        "recipient_case_count": 3,
        "expires_at": NOW + timedelta(days=10),
        "now": NOW,
    }
    values.update(overrides)
    return flag_policy.new_pending_flag(**values)


def test_new_flag_is_pending_with_live_support_and_version_one() -> None:
    flag = pending_flag()
    assert flag.status is FlagStatus.PENDING
    assert flag.supporting_case_count == 3
    assert flag.version == 1
    assert flag.approved_by is None and flag.approved_at is None


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"supporting_case_count": 0}, Reason.NO_SUPPORTING_CASES),
        ({"expires_at": NOW}, Reason.EXPIRY_NOT_IN_FUTURE),
        ({"expires_at": NOW - timedelta(days=1)}, Reason.EXPIRY_NOT_IN_FUTURE),
        ({"expires_at": datetime(2027, 1, 1)}, Reason.EXPIRY_NOT_IN_FUTURE),
        ({"reason_codes": ()}, Reason.REASON_CODES_INVALID),
        ({"reason_codes": ("MULTIPLE_REPORTS",), "supporting_case_count": 1}, Reason.REASON_CODE_UNSUPPORTED),
        (
            {"reason_codes": ("SHARED_RECIPIENT_ACCOUNT",), "recipient_case_count": 1},
            Reason.REASON_CODE_UNSUPPORTED,
        ),
    ],
)
def test_new_flag_rejects_invalid_state(overrides: dict[str, object], reason: Reason) -> None:
    with pytest.raises(InvalidValue) as raised:
        pending_flag(**overrides)
    assert raised.value.reason is reason


def test_flag_allows_null_expiry() -> None:
    assert pending_flag(expires_at=None).expires_at is None


def test_approve_sets_reviewer_support_and_timestamps() -> None:
    flag = pending_flag(supporting_case_count=2)
    approved = flag_policy.approve(
        flag,
        supporting_case_count=4,
        recipient_case_count=4,
        reviewer="staff-demo",
        note="ok",
        now=NOW + timedelta(minutes=1),
    )
    assert approved.status is FlagStatus.APPROVED
    assert approved.supporting_case_count == 4
    assert approved.approved_by == approved.reviewed_by == "staff-demo"
    assert approved.approved_at == approved.reviewed_at == NOW + timedelta(minutes=1)
    assert approved.review_note == "ok"


def test_approve_requires_pending_support_and_future_expiry() -> None:
    flag = pending_flag()
    with pytest.raises(InvalidValue) as no_support:
        flag_policy.approve(
            flag, supporting_case_count=0, recipient_case_count=0, reviewer="s", note=None, now=NOW
        )
    assert no_support.value.reason is Reason.NO_SUPPORTING_CASES
    with pytest.raises(InvalidValue) as expired:
        flag_policy.approve(
            flag,
            supporting_case_count=3,
            recipient_case_count=3,
            reviewer="s",
            note=None,
            now=NOW + timedelta(days=11),
        )
    assert expired.value.reason is Reason.EXPIRY_NOT_IN_FUTURE
    with pytest.raises(InvalidValue) as reduced:
        flag_policy.approve(
            flag, supporting_case_count=1, recipient_case_count=1, reviewer="s", note=None, now=NOW
        )
    assert reduced.value.reason is Reason.REASON_CODE_UNSUPPORTED
    approved = flag_policy.approve(
        flag, supporting_case_count=3, recipient_case_count=3, reviewer="s", note=None, now=NOW
    )
    for action in (
        lambda: flag_policy.approve(
            approved, supporting_case_count=3, recipient_case_count=3, reviewer="s", note=None, now=NOW
        ),
        lambda: flag_policy.reject(approved, reviewer="s", reason="r", now=NOW),
    ):
        with pytest.raises(InvalidTransition) as raised:
            action()
        assert raised.value.reason is Reason.FLAG_NOT_PENDING


def test_reject_and_revoke_transitions() -> None:
    flag = pending_flag()
    rejected = flag_policy.reject(flag, reviewer="s", reason="weak", now=NOW)
    assert rejected.status is FlagStatus.REJECTED
    assert rejected.approved_at is None and rejected.review_note == "weak"
    with pytest.raises(InvalidTransition):
        flag_policy.revoke(rejected, reviewer="s", reason="r", now=NOW)
    with pytest.raises(InvalidTransition):
        flag_policy.revoke(flag, reviewer="s", reason="r", now=NOW)
    approved = flag_policy.approve(
        flag, supporting_case_count=3, recipient_case_count=3, reviewer="s", note=None, now=NOW
    )
    revoked = flag_policy.revoke(approved, reviewer="t", reason="appeal", now=NOW)
    assert revoked.status is FlagStatus.REVOKED
    assert revoked.approved_at == approved.approved_at
    assert flag_policy.was_ever_public(revoked)
    assert not flag_policy.was_ever_public(rejected)
    with pytest.raises(InvalidTransition):
        flag_policy.revoke(revoked, reviewer="t", reason="again", now=NOW)


def test_is_active_covers_pending_and_unexpired_approved_only() -> None:
    flag = pending_flag()
    approved = flag_policy.approve(
        flag, supporting_case_count=3, recipient_case_count=3, reviewer="s", note=None, now=NOW
    )
    assert flag_policy.is_active(flag, NOW)
    assert flag_policy.is_active(approved, NOW)
    assert not flag_policy.is_active(approved, NOW + timedelta(days=11))
    assert not flag_policy.is_active(flag_policy.revoke(approved, reviewer="s", reason="r", now=NOW), NOW)


def test_appeal_transitions_only_from_open() -> None:
    appeal = appeal_policy.new_open_appeal(
        appeal_id=uuid4(), flag_id=uuid4(), receipt="GV-APL-ABCD2345", contact_email="a@b.co", statement="x" * 20, now=NOW
    )
    assert appeal.status is AppealStatus.OPEN and appeal.resolved_at is None
    resolved = appeal_policy.resolve(appeal, note="done", now=NOW)
    assert resolved.status is AppealStatus.RESOLVED and resolved.resolved_at == NOW
    rejected = appeal_policy.reject(appeal, note="no", now=NOW)
    assert rejected.status is AppealStatus.REJECTED
    for closed in (resolved, rejected):
        for action in (appeal_policy.resolve, appeal_policy.reject):
            with pytest.raises(InvalidTransition) as raised:
                action(closed, note="n", now=NOW)
            assert raised.value.reason is Reason.APPEAL_NOT_OPEN


def test_receipt_matches_schema_pattern() -> None:
    import re

    for _ in range(50):
        assert re.fullmatch(r"GV-APL-[A-Z0-9]{6,12}", appeal_policy.generate_receipt())
    assert len({appeal_policy.generate_receipt() for _ in range(50)}) > 1


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Owner@Example.COM", "owner@example.com"), ("  a.b+tag@mail.vn ", "a.b+tag@mail.vn")],
)
def test_email_is_lowercased_and_trimmed(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "plain",
        "a@b",
        "@example.com",
        "a b@example.com",
        "a@@example.com",
        "a..b@example.com",
        ".a@example.com",
        "a@exa mple.com",
        "a@-example.com",
        "x" * 65 + "@example.com",
        "a@" + "b" * 250 + ".com",
        None,
    ],
)
def test_email_rejects_invalid(raw: object) -> None:
    with pytest.raises(InvalidValue) as raised:
        normalize_email(raw)
    assert raised.value.reason is Reason.EMAIL_INVALID


def test_statement_is_trimmed_and_bounded() -> None:
    assert normalize_statement("  " + "a" * 20 + "  ") == "a" * 20
    assert len(normalize_statement("a" * 5000)) == 5000
    for bad in ("a" * 19, "   " + "a" * 19 + "   ", "a" * 5001, "ok" * 20 + "\x00", 5):
        with pytest.raises(InvalidValue) as raised:
            normalize_statement(bad)
        assert raised.value.reason is Reason.STATEMENT_INVALID


def test_notes_and_reviewers_are_validated() -> None:
    assert normalize_note(None, required=False) is None
    assert normalize_note("   ", required=False) is None
    assert normalize_note(" ok ", required=True) == "ok"
    for bad in (None, "  ", "x" * 1001, "bad\x00"):
        with pytest.raises(InvalidValue):
            normalize_note(bad, required=True)
    assert normalize_reviewer("staff-demo") == "staff-demo"
    for bad in ("", "x" * 129, "bad name", None, "-start"):
        with pytest.raises(InvalidValue):
            normalize_reviewer(bad)


def test_status_level_and_page_size_parsers() -> None:
    assert flag_policy.parse_flag_status("pending") is FlagStatus.PENDING
    assert flag_policy.parse_risk_level("low") is RiskLevel.LOW
    assert appeal_policy.parse_appeal_status("open") is AppealStatus.OPEN
    assert appeal_policy.parse_page_size(100) == 100
    for call, value in (
        (flag_policy.parse_flag_status, "safe"),
        (flag_policy.parse_risk_level, "unknown"),
        (appeal_policy.parse_appeal_status, "deleted"),
        (appeal_policy.parse_page_size, 0),
        (appeal_policy.parse_page_size, 101),
        (appeal_policy.parse_page_size, True),
    ):
        with pytest.raises(InvalidValue):
            call(value)


def test_etag_round_trip() -> None:
    assert format_etag(7) == '"7"'
    assert etag_matches('"7"', 7) and etag_matches('W/"7"', 7)
    assert not etag_matches('"8"', 7) and not etag_matches("7", 7)
