from datetime import timedelta, timezone

from conftest import at, field, make_tx

from giovang_agent.schemas import VN_TZ, Direction, ExclusionReason
from giovang_agent.tools import build_timeline, compute_damage, last_outgoing_at

R = ExclusionReason


def test_lan_case_damage(lan_case):
    damage = compute_damage(lan_case)
    assert damage.confirmed_only is True
    assert damage.total_out_vnd == 6_700_000
    assert damage.total_in_vnd == 260_000
    assert damage.net_loss_vnd == 6_440_000
    assert damage.excluded_reasons == {}
    assert damage.out_by_counterparty_vnd == {"0987654321": 1_700_000, "0555666777": 5_000_000}


def test_unconfirmed_amount_only_in_preview(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", confirmed=False)
    official = compute_damage(lan_case)
    assert official.net_loss_vnd == 1_440_000
    assert official.excluded_reasons == {"tx-4": R.UNCONFIRMED}
    preview = compute_damage(lan_case, confirmed_only=False)
    assert preview.confirmed_only is False
    assert preview.net_loss_vnd == 6_440_000


def test_related_must_be_confirmed_for_official_figure(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48",
                          related=field(True, confirmed=False, source=None))
    assert compute_damage(lan_case).excluded_reasons == {"tx-4": R.UNCONFIRMED}
    assert compute_damage(lan_case, confirmed_only=False).net_loss_vnd == 6_440_000


def test_unrelated_statement_line_is_not_counted(lan_case):
    """Review blocker 3: dòng lương 10 triệu trên sao kê đưa thiệt hại về 0."""
    salary = make_tx("tx-8", "in", 10_000_000, "09:00", account="0123123123", related=False)
    damage = compute_damage([*lan_case, salary])
    assert damage.net_loss_vnd == 6_440_000
    assert damage.excluded_reasons == {"tx-8": R.NOT_RELATED}
    assert compute_damage([*lan_case, salary], confirmed_only=False).net_loss_vnd == 6_440_000


def test_missing_amount_is_excluded_not_zero():
    txs = [make_tx("tx-1", "out", None, "14:05"), make_tx("tx-2", "out", 300_000, "14:06", account="0111222333")]
    damage = compute_damage(txs)
    assert damage.net_loss_vnd == 300_000
    assert damage.excluded_reasons == {"tx-1": R.MISSING_DATA}


def test_net_loss_never_negative():
    txs = [make_tx("tx-1", "out", 200_000, "14:05"), make_tx("tx-2", "in", 260_000, "14:12")]
    assert compute_damage(txs).net_loss_vnd == 0


def test_unconfirmed_account_is_hidden_in_official_breakdown(lan_case):
    """Review mục 5: số tài khoản chưa xác nhận không được vào bảng chính thức."""
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48",
                          counterparty_account=field("0555666777", confidence="low", confirmed=False))
    official = compute_damage(lan_case)
    assert official.out_by_counterparty_vnd == {"0987654321": 1_700_000, "unknown": 5_000_000}
    preview = compute_damage(lan_case, confirmed_only=False)
    assert preview.out_by_counterparty_vnd["0555666777"] == 5_000_000
    entry = build_timeline(lan_case).entries[-1]
    assert entry.counterparty_account is None


def test_lan_case_timeline_order_and_running_total(lan_case):
    timeline = build_timeline(list(reversed(lan_case)))
    assert [e.transaction_id for e in timeline.entries] == ["tx-1", "tx-2", "tx-3", "tx-4"]
    assert [e.running_net_out_vnd for e in timeline.entries] == [200_000, -60_000, 1_440_000, 6_440_000]
    assert timeline.entries[1].direction == Direction.IN
    assert timeline.untimed_transaction_ids == []


def test_timeline_uses_same_set_as_damage(lan_case):
    """Review mục 6: giờ chưa xác nhận không được làm dòng thời gian lệch với thiệt hại."""
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48",
                          occurred_at=field(at("14:48"), confirmed=False))
    timeline = build_timeline(lan_case)
    damage = compute_damage(lan_case)
    assert damage.net_loss_vnd == 6_440_000
    assert timeline.untimed_transaction_ids == ["tx-4"]
    counted = {e.transaction_id for e in timeline.entries} | set(timeline.untimed_transaction_ids)
    assert counted == set(damage.counted_transaction_ids)


def test_timeline_skips_excluded_transactions(lan_case):
    salary = make_tx("tx-8", "in", 10_000_000, "09:00", related=False)
    timeline = build_timeline([*lan_case, salary])
    assert "tx-8" not in {e.transaction_id for e in timeline.entries}
    assert timeline.entries[-1].running_net_out_vnd == 6_440_000


def test_timeline_converts_to_vietnam_time():
    utc_time = at("14:48").astimezone(timezone.utc)
    tx = make_tx("tx-1", "out", 100_000, None, occurred_at=field(utc_time))
    entry = build_timeline([tx]).entries[0]
    assert entry.occurred_at.utcoffset() == timedelta(hours=7)
    assert entry.occurred_at.hour == 14


def test_last_outgoing_at(lan_case):
    assert last_outgoing_at(lan_case, now=at("15:00")) == at("14:48")


def test_last_outgoing_at_ignores_incoming_unrelated_and_future():
    txs = [
        make_tx("tx-1", "out", 100_000, "14:00"),
        make_tx("tx-2", "in", 100_000, "15:00"),
        make_tx("tx-3", "out", 100_000, "14:30", related=False),
        make_tx("tx-4", "out", 100_000, "14:40", occurred_at=field(at("14:40", day=30))),
    ]
    assert last_outgoing_at(txs, now=at("15:10")) == at("14:00")


def test_last_outgoing_at_counts_unknown_direction_by_default():
    txs = [make_tx("tx-1", "out", 100_000, "14:00"), make_tx("tx-2", None, 5_000_000, "14:48")]
    assert last_outgoing_at(txs, now=at("14:50")) == at("14:48")
    assert last_outgoing_at(txs, now=at("14:50"), include_unknown_direction=False) == at("14:00")


def test_last_outgoing_at_requires_timezone():
    import pytest

    with pytest.raises(ValueError):
        last_outgoing_at([], now=at("14:00").replace(tzinfo=None))
    assert VN_TZ.utcoffset(None) == timedelta(hours=7)
