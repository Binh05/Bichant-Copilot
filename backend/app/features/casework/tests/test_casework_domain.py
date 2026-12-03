import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.features.casework.domain.case_policy import (
    status_after_change,
    status_after_edit,
    validate_helper_info,
)
from app.features.casework.domain.duplicates import DUPLICATE_WINDOW, same_transaction
from app.features.casework.domain.errors import InvalidImage, InvalidValue
from app.features.casework.domain.etag import etag_matches, format_etag
from app.features.casework.domain.field_schemas import (
    KNOWN_FIELD_KEYS,
    validate_confirmed_value,
)
from app.features.casework.domain.gaps import (
    REQUIRED_FIELD_KEYS,
    confirmation_blockers,
    plan_questions,
    resolve_conflicts,
)
from app.features.casework.domain.images import inspect_image, sanitize_filename
from app.features.casework.domain.normalization import (
    bank_account_identity,
    mask_phone,
    mask_url,
    normalize_phone,
    normalize_url,
)
from app.features.casework.domain.records import (
    ExtractedField,
    FollowUpQuestion,
    Transaction,
)
from app.features.casework.domain.snapshots import (
    DocumentTarget,
    SnapshotInputs,
    SnapshotTransaction,
    build_snapshot,
    digest_snapshot,
    missing_inputs,
)
from app.features.casework.domain.states import (
    CaseStatus,
    Direction,
    DocumentType,
    FieldStatus,
    QuestionStatus,
    ReporterRole,
)
from app.features.casework.domain.text_extraction import extract_text_candidates
from app.features.casework.domain.timeline import calculate_totals
from app.features.casework.tests.support import jpeg_bytes, png_bytes

NOW = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)


def make_transaction(direction: Direction, amount: int, *, confirmed: bool = True, minute: int = 0) -> Transaction:
    return Transaction(
        id=uuid4(),
        case_id=uuid4(),
        evidence_id=None,
        counterparty_entity_id=None,
        direction=direction,
        amount_vnd=amount,
        occurred_at=NOW + timedelta(minutes=minute),
        transaction_code=None,
        bank_name="Vietcombank",
        counterparty_name=None,
        is_confirmed=confirmed,
        created_at=NOW,
        updated_at=NOW,
        version=1,
    )


def make_field(
    key: str,
    raw: object,
    status: FieldStatus = FieldStatus.EXTRACTED,
    confirmed: object = None,
) -> ExtractedField:
    return ExtractedField(
        id=uuid4(),
        case_id=uuid4(),
        evidence_id=None,
        field_key=key,
        raw_value=raw,
        confidence=0.9,
        status=status,
        confirmed_value=confirmed,
        confirmed_at=NOW if status is FieldStatus.CONFIRMED else None,
        created_at=NOW,
        updated_at=NOW,
        version=1,
    )


def make_question(number: int, question: str, status: QuestionStatus) -> FollowUpQuestion:
    return FollowUpQuestion(
        id=uuid4(),
        case_id=uuid4(),
        sequence_no=number,
        question=question,
        reason="reason",
        answer=None,
        status=status,
        answered_at=None,
        created_at=NOW,
    )


def test_calculator_reproduces_documented_vector() -> None:
    transactions = [
        make_transaction(Direction.OUTGOING, 200_000),
        make_transaction(Direction.INCOMING, 260_000),
        make_transaction(Direction.OUTGOING, 1_500_000),
        make_transaction(Direction.OUTGOING, 5_000_000),
    ]
    totals = calculate_totals(transactions)
    assert (totals.total_outgoing_vnd, totals.total_incoming_vnd, totals.loss_vnd) == (
        6_700_000,
        260_000,
        6_440_000,
    )


def test_calculator_ignores_unconfirmed_and_clamps_negative_loss() -> None:
    transactions = [
        make_transaction(Direction.OUTGOING, 9_000_000, confirmed=False),
        make_transaction(Direction.OUTGOING, 100_000),
        make_transaction(Direction.INCOMING, 400_000),
    ]
    totals = calculate_totals(transactions)
    assert totals.total_outgoing_vnd == 100_000
    assert totals.loss_vnd == 0


def test_calculator_matches_independent_computation_for_random_vectors() -> None:
    generator = random.Random(7)
    for _ in range(50):
        movements = [
            (generator.choice(list(Direction)), generator.randint(1, 50_000_000), generator.random() < 0.8)
            for _ in range(generator.randint(0, 12))
        ]
        transactions = [make_transaction(direction, amount, confirmed=confirmed) for direction, amount, confirmed in movements]
        outgoing = sum(amount for direction, amount, ok in movements if ok and direction is Direction.OUTGOING)
        incoming = sum(amount for direction, amount, ok in movements if ok and direction is Direction.INCOMING)
        totals = calculate_totals(transactions)
        assert isinstance(totals.loss_vnd, int)
        assert totals.total_outgoing_vnd == outgoing
        assert totals.total_incoming_vnd == incoming
        assert totals.loss_vnd == max(outgoing - incoming, 0)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0912 345 678", "+84912345678"),
        ("+84 912.345.678", "+84912345678"),
        ("84912345678", "+84912345678"),
        ("+14155550123", "+14155550123"),
    ],
)
def test_phone_normalization(raw: str, expected: str) -> None:
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", ["", "12345", "0912", "+84 12", "abcdefghij", 912345678, "+8491234567890"])
def test_phone_normalization_rejects_unsure_values(raw: object) -> None:
    with pytest.raises(InvalidValue):
        normalize_phone(raw)


def test_masks_hide_identifiers() -> None:
    identity = bank_account_identity(" 9704-1234 5678 ", "vcb")
    assert identity.normalized == "VCB:970412345678"
    assert identity.masked == "VCB •••• 5678"
    assert mask_phone("+84912345678") == "09••••5678"
    assert normalize_url("HTTPS://Evil.Example:443/Pay?x=1#frag") == "https://evil.example/Pay?x=1"
    assert mask_url("https://evil.example/Pay?x=1") == "evil.example"


@pytest.mark.parametrize("raw", ["ftp://x.example", "https://user:pw@x.example", "javascript:alert(1)", "https://", "https://a b.example"])
def test_url_normalization_rejects_unsafe(raw: str) -> None:
    with pytest.raises(InvalidValue):
        normalize_url(raw)


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("victim.full_name", "  Nguyen\u0007 Thi Lan ", "Nguyen Thi Lan"),
        ("victim.phone", "0912345678", "+84912345678"),
        ("incident.started_at", "2026-11-29T14:05:00+07:00", "2026-11-29T07:05:00Z"),
        ("transaction.amount_vnd", 1_500_000, 1_500_000),
        ("transaction.direction", "outgoing", "outgoing"),
        ("recipient.account_number", {"account_number": "9704 1234", "bank_code": "vcb"}, {"account_number": "97041234", "bank_code": "VCB"}),
        ("contact.url", "http://Scam.Example/", "http://scam.example/"),
    ],
)
def test_field_schemas_accept_and_normalize(key: str, value: object, expected: object) -> None:
    assert validate_confirmed_value(key, value) == expected


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("victim.full_name", ""),
        ("victim.full_name", "x" * 201),
        ("victim.full_name", 5),
        ("incident.started_at", "2026-11-29T14:05:00"),
        ("incident.started_at", "yesterday"),
        ("transaction.amount_vnd", 1.5),
        ("transaction.amount_vnd", True),
        ("transaction.amount_vnd", 0),
        ("transaction.amount_vnd", "100"),
        ("transaction.direction", "sideways"),
        ("recipient.account_number", "970412345678"),
        ("recipient.account_number", {"account_number": "970412345678"}),
        ("recipient.account_number", {"account_number": "970412345678", "bank_code": "VCB", "extra": 1}),
        ("recipient.account_number", {"account_number": "12", "bank_code": "VCB"}),
        ("contact.phone", "not a phone"),
        ("unknown.key", "value"),
    ],
)
def test_field_schemas_reject_invalid_values(key: str, value: object) -> None:
    with pytest.raises(InvalidValue):
        validate_confirmed_value(key, value)


def test_every_extractable_key_has_a_schema() -> None:
    assert {
        "victim.full_name",
        "victim.phone",
        "victim.address",
        "incident.summary",
        "incident.started_at",
        "transaction.amount_vnd",
        "transaction.direction",
        "transaction.occurred_at",
        "transaction.code",
        "recipient.account_number",
        "recipient.name",
        "contact.phone",
        "contact.url",
    } == set(KNOWN_FIELD_KEYS)


def test_image_inspection_accepts_real_headers_and_rejects_others() -> None:
    png = inspect_image(png_bytes(b"a", 640, 480))
    jpeg = inspect_image(jpeg_bytes(b"a", 800, 600))
    assert (png.mime_type, png.extension, png.width, png.height) == ("image/png", "png", 640, 480)
    assert (jpeg.mime_type, jpeg.extension, jpeg.width, jpeg.height) == ("image/jpeg", "jpg", 800, 600)
    for kind, data in (
        ("unsupported", b"GIF89a" + b"\x00" * 40),
        ("unsupported", b""),
        ("corrupt", b"\x89PNG\r\n\x1a\n" + b"junk"),
        ("corrupt", b"\xff\xd8\xff\xe0\x00\x10JFIF"),
        ("pixel_limit", png_bytes(b"", 30_000, 30_000)),
        ("pixel_limit", png_bytes(b"", 10_000, 10_000)),
        ("too_large", png_bytes(b"x" * (5 * 1024 * 1024))),
    ):
        with pytest.raises(InvalidImage) as raised:
            inspect_image(data)
        assert raised.value.kind == kind


def test_filename_sanitizing_removes_paths_and_controls() -> None:
    assert sanitize_filename("..\\..\\evil/../shot\u0000.png") == "shot.png"
    assert sanitize_filename(None) is None
    with pytest.raises(InvalidValue):
        sanitize_filename("a" * 256)


def test_question_planning_respects_lifetime_cap() -> None:
    questions = plan_questions([], [])
    assert [item.sequence_no for item in questions] == [1, 2, 3]
    spent = [make_question(index + 1, f"q{index}", QuestionStatus.SKIPPED) for index in range(3)]
    assert plan_questions([], spent) == []
    asked = [make_question(1, questions[0].question, QuestionStatus.PENDING)]
    remaining = plan_questions([], asked)
    assert [item.sequence_no for item in remaining] == [2, 3]
    assert all(item.question != questions[0].question for item in remaining)


def test_question_planning_skips_present_fields() -> None:
    fields = [make_field("recipient.account_number", {"account_number": "123456", "bank_code": "VCB"})]
    keys = {item.question for item in plan_questions(fields, [])}
    assert len(keys) == len(REQUIRED_FIELD_KEYS) - 1


def test_conflicts_are_detected_and_cleared() -> None:
    first = make_field("victim.phone", "0912345678")
    second = make_field("victim.phone", "0987654321")
    changes = resolve_conflicts([first, second])
    assert changes == {first.id: FieldStatus.CONFLICT, second.id: FieldStatus.CONFLICT}
    same = make_field("victim.phone", "+84 912 345 678")
    assert resolve_conflicts([first, same]) == {}
    healed = make_field("victim.phone", "0912345678", FieldStatus.CONFLICT)
    assert resolve_conflicts([healed]) == {healed.id: FieldStatus.EXTRACTED}


def test_confirmation_blockers_cover_missing_pending_and_conflict() -> None:
    conflict = make_field("victim.phone", "0912345678", FieldStatus.CONFLICT)
    blockers = confirmation_blockers([conflict], [make_question(1, "q", QuestionStatus.PENDING)])
    codes = {(item.field, item.code) for item in blockers}
    assert ("follow_up_questions", "QUESTION_PENDING") in codes
    assert ("victim.phone", "FIELD_CONFLICT") in codes
    assert ("recipient.account_number", "FIELD_REQUIRED") in codes
    confirmed = [
        make_field(key, "x", FieldStatus.CONFIRMED, confirmed="x") for key in REQUIRED_FIELD_KEYS
    ]
    assert confirmation_blockers(confirmed, []) == []


def test_text_candidates_are_structured_and_bounded() -> None:
    text = "Goi 0912 345 678 hoac +84987654321, vao https://Scam.Example/pay?id=1. So tai khoan 970412345678901"
    candidates = {(item.field_key, item.value) for item in extract_text_candidates(text)}
    assert candidates == {
        ("contact.phone", "+84912345678"),
        ("contact.phone", "+84987654321"),
        ("contact.url", "https://scam.example/pay?id=1"),
    }
    assert extract_text_candidates("khong co gi") == []


RECEIPT_EVIDENCE = uuid4()
STATEMENT_EVIDENCE = uuid4()
RECEIPT_AT = NOW + timedelta(minutes=48)


def receipt_row(**changes: Any) -> Transaction:
    base = make_transaction(Direction.OUTGOING, 5_000_000, minute=48)
    return replace(base, **{"evidence_id": RECEIPT_EVIDENCE, "transaction_code": "FT0004", **changes})


def statement_line(**changes: Any) -> Transaction:
    base = make_transaction(Direction.OUTGOING, 5_000_000, minute=49)
    return replace(base, **{"evidence_id": STATEMENT_EVIDENCE, **changes})


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, True),
        ({"transaction_code": "FT0004"}, True),
        ({"transaction_code": ""}, True),
        ({"transaction_code": "FT9999"}, False),
        ({"direction": Direction.INCOMING}, False),
        ({"amount_vnd": 5_000_001}, False),
        ({"occurred_at": RECEIPT_AT + DUPLICATE_WINDOW}, True),
        ({"occurred_at": RECEIPT_AT - DUPLICATE_WINDOW}, True),
        ({"occurred_at": RECEIPT_AT + DUPLICATE_WINDOW + timedelta(seconds=1)}, False),
        ({"occurred_at": RECEIPT_AT + timedelta(minutes=3)}, False),
        ({"evidence_id": RECEIPT_EVIDENCE}, False),
        ({"evidence_id": None}, True),
    ],
)
def test_same_transaction_matches_one_transfer_seen_on_two_pieces_of_evidence(
    changes: dict[str, Any],
    expected: bool,
) -> None:
    receipt = receipt_row()
    candidate = statement_line(**changes)
    assert same_transaction(receipt, candidate) is expected
    assert same_transaction(candidate, receipt) is expected


def test_same_transaction_treats_rows_without_evidence_as_separate_sources() -> None:
    assert same_transaction(receipt_row(evidence_id=None), statement_line(evidence_id=None)) is True


def test_snapshot_digest_is_stable_and_changes_with_confirmed_data() -> None:
    fields = [
        make_field("victim.full_name", "x", FieldStatus.CONFIRMED, confirmed="Nguyen Thi Lan"),
        make_field("victim.phone", "x", FieldStatus.CONFIRMED, confirmed="+84912345678"),
    ]

    def snapshot_transaction(amount: int) -> SnapshotTransaction:
        return SnapshotTransaction(Direction.OUTGOING, amount, NOW, "FT1", "Vietcombank", None, None)

    target = DocumentTarget(DocumentType.TRACE_REQUEST, "Vietcombank")
    first = build_snapshot(target, SnapshotInputs(fields, [snapshot_transaction(100)], []))
    again = build_snapshot(target, SnapshotInputs(fields, [snapshot_transaction(100)], []))
    changed = build_snapshot(target, SnapshotInputs(fields, [snapshot_transaction(101)], []))
    assert digest_snapshot(first) == digest_snapshot(again)
    assert digest_snapshot(first) != digest_snapshot(changed)
    assert missing_inputs(target, first) == []
    other_bank = build_snapshot(DocumentTarget(DocumentType.TRACE_REQUEST, "Techcombank"), SnapshotInputs(fields, [snapshot_transaction(100)], []))
    assert missing_inputs(DocumentTarget(DocumentType.TRACE_REQUEST, "Techcombank"), other_bank) == ["transactions"]


def test_state_helpers_and_helper_info() -> None:
    assert status_after_change(CaseStatus.READY) is CaseStatus.PROCESSING
    assert status_after_change(CaseStatus.CREATED) is CaseStatus.CREATED
    assert status_after_edit(CaseStatus.NEEDS_REVIEW) is CaseStatus.NEEDS_REVIEW
    assert status_after_edit(CaseStatus.READY) is CaseStatus.PROCESSING
    assert validate_helper_info(ReporterRole.VICTIM, None) is None
    assert validate_helper_info(ReporterRole.HELPER, {"name": " An ", "relationship": "con"}) == {
        "name": "An",
        "relationship": "con",
    }
    for role, info in ((ReporterRole.VICTIM, {"name": "x"}), (ReporterRole.HELPER, None), (ReporterRole.HELPER, {"name": "x"})):
        with pytest.raises(InvalidValue):
            validate_helper_info(role, info)


def test_etag_round_trip() -> None:
    assert etag_matches(format_etag(3), 3)
    assert etag_matches('W/"3"', 3)
    assert not etag_matches('"4"', 3)
    assert not etag_matches("3", 3)
