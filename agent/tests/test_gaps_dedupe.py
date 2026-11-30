from conftest import field, make_tx

from giovang_agent.schemas import Evidence, GapKind
from giovang_agent.tools import compute_damage, find_gaps, merge_transactions, select_questions


def _evidence(eid: str, digest_char: str) -> Evidence:
    return Evidence(id=eid, kind="image", sha256=digest_char * 64, mime="image/png", size_bytes=1000)


def test_complete_lan_case_has_no_gaps(lan_case):
    assert find_gaps(lan_case) == []


def test_lan_case_cut_transaction_ref_is_asked(lan_case):
    """Kịch bản giám khảo bước 1: ảnh giao dịch 5 triệu bị cắt mất mã giao dịch."""
    lan_case[3] = make_tx(
        "tx-4", "out", 5_000_000, "14:48", confirmed=False,
        transaction_ref=field(None, confidence="low", confirmed=False),
    )
    gaps = find_gaps(lan_case)
    assert [g.code for g in gaps] == ["missing:tx-4:transaction_ref"]
    assert gaps[0].severity == 2
    assert [g.code for g in select_questions(gaps)] == ["missing:tx-4:transaction_ref"]


def test_incoming_transfer_needs_only_amount_and_time():
    tx = make_tx("tx-2", "in", 260_000, "14:12", account=None, bank=None, confirmed=False)
    assert find_gaps([tx]) == []


def test_unknown_direction_is_missing():
    tx = make_tx("tx-1", None, 200_000, "14:05", confirmed=False)
    assert [g.code for g in find_gaps([tx])] == ["missing:tx-1:direction"]


def test_low_confidence_amount_is_flagged_until_confirmed():
    tx = make_tx("tx-1", "out", 200_000, "14:05", confirmed=False,
                 amount_vnd=field(200_000, confidence="low", confirmed=False))
    gaps = find_gaps([tx])
    assert [(g.kind, g.field, g.severity) for g in gaps] == [(GapKind.LOW_CONFIDENCE, "amount_vnd", 3)]

    tx = make_tx("tx-1", "out", 200_000, "14:05", amount_vnd=field(200_000, confidence="low", confirmed=True))
    assert find_gaps([tx]) == []


def test_user_confirmed_missing_field_is_not_asked_again():
    tx = make_tx("tx-1", "out", 200_000, "14:05", transaction_ref=field(None, confirmed=True))
    assert find_gaps([tx]) == []


def test_select_questions_caps_total_at_three():
    tx = make_tx("tx-1", None, None, None, ref="", account=None, bank=None, own_bank=None,
                 confirmed=False, transaction_ref=field(None, confirmed=False))
    gaps = find_gaps([tx])
    assert len(gaps) == 3  # hướng chưa rõ: chỉ hỏi direction, amount, time
    assert len(select_questions(gaps)) == 3
    assert len(select_questions(gaps, asked_gap_codes=["x", "y"])) == 1
    assert select_questions(gaps, asked_gap_codes=["x", "y", "z"]) == []


def test_select_questions_skips_already_asked(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", transaction_ref=field(None, confirmed=False))
    gaps = find_gaps(lan_case)
    assert select_questions(gaps, asked_gap_codes=["missing:tx-4:transaction_ref"]) == []


def test_receipt_and_statement_of_same_transfer_are_merged(lan_case):
    """Biên lai và sao kê cùng một giao dịch 5 triệu: không được tính hai lần."""
    statement_copy = make_tx("tx-9", "out", 5_000_000, "14:49", ref="FTTX40001",
                             account="0555666777", bank="MBB", sources=["img-statement"])
    merged = merge_transactions([*lan_case, statement_copy])
    assert [tx.id for tx in merged] == ["tx-1", "tx-2", "tx-3", "tx-4"]
    assert merged[3].source_image_ids == ["img-tx-4", "img-statement"]
    assert compute_damage(merged).net_loss_vnd == 6_440_000
    assert find_gaps(merged) == []


def test_merge_prefers_confirmed_then_higher_confidence():
    a = make_tx("tx-1", "out", 200_000, "14:05", ref="FT0001",
                counterparty_name=field("NGUYEN VAN A", confidence="low", confirmed=False))
    b = make_tx("tx-2", "out", 200_000, "14:05", ref="FT0001",
                counterparty_name=field("NGUYEN VAN AN", confidence="high", confirmed=False))
    merged = merge_transactions([a, b])
    assert len(merged) == 1
    assert merged[0].counterparty_name.value == "NGUYEN VAN AN"


def test_same_ref_different_amount_is_conflict():
    a = make_tx("tx-1", "out", 5_000_000, "14:48", ref="FT123456")
    b = make_tx("tx-2", "out", 500_000, "14:48", ref="FT123456")
    merged = merge_transactions([a, b])
    assert len(merged) == 2
    gaps = find_gaps(merged)
    assert [(g.kind, g.field) for g in gaps] == [(GapKind.CONFLICT, "amount_vnd")]
    assert gaps[0].transaction_ids == ["tx-1", "tx-2"]


def test_same_amount_close_time_without_ref_is_possible_duplicate():
    a = make_tx("tx-1", "out", 5_000_000, "14:48", transaction_ref=field(None, confirmed=True))
    b = make_tx("tx-2", "out", 5_000_000, "14:49", transaction_ref=field(None, confirmed=True))
    gaps = find_gaps(merge_transactions([a, b]))
    assert [g.code for g in gaps] == ["possible_duplicate:tx-1+tx-2"]


def test_different_refs_are_distinct_transfers():
    a = make_tx("tx-1", "out", 5_000_000, "14:48", ref="FT0001")
    b = make_tx("tx-2", "out", 5_000_000, "14:48", ref="FT0002")
    assert find_gaps(merge_transactions([a, b])) == []


def test_duplicate_image_is_reported_not_asked(lan_case):
    evidence = [_evidence("img-1", "a"), _evidence("img-2", "a"), _evidence("img-3", "b")]
    gaps = find_gaps(lan_case, evidence)
    assert [(g.kind, g.evidence_ids) for g in gaps] == [(GapKind.DUPLICATE_IMAGE, ["img-1", "img-2"])]
    assert select_questions(gaps) == []
