from datetime import timedelta, timezone

import pytest
from conftest import at, field, make_tx

from giovang_agent.schemas import Direction, ExclusionReason
from giovang_agent.tools import build_timeline, compute_damage, is_fully_confirmed, last_outgoing_at

R = ExclusionReason


def test_lan_case_damage(lan_case):
    damage = compute_damage(lan_case)
    assert damage.confirmed_only is True
    assert (damage.total_out_vnd, damage.total_in_vnd, damage.net_loss_vnd) == (6_700_000, 260_000, 6_440_000)
    assert damage.excluded_reasons == {}
    assert damage.out_by_counterparty_vnd == {"0987654321": 1_700_000, "0555666777": 5_000_000}
    assert is_fully_confirmed(lan_case)


def test_unconfirmed_amount_only_in_preview(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", confirmed=False)
    assert compute_damage(lan_case).net_loss_vnd == 1_440_000
    assert compute_damage(lan_case).excluded_reasons == {"tx-4": R.UNCONFIRMED}
    assert compute_damage(lan_case, confirmed_only=False).net_loss_vnd == 6_440_000
    assert not is_fully_confirmed(lan_case)


def test_role_must_be_confirmed_for_official_figure(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", role=field("scam_transfer", confirmed=False))
    assert compute_damage(lan_case).excluded_reasons == {"tx-4": R.UNCONFIRMED}
    assert compute_damage(lan_case, confirmed_only=False).net_loss_vnd == 6_440_000


def test_unclear_role_counts_in_preview_but_not_official(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", role="unclear")
    assert compute_damage(lan_case).excluded_reasons == {"tx-4": R.UNCONFIRMED}
    assert compute_damage(lan_case, confirmed_only=False).net_loss_vnd == 6_440_000


@pytest.mark.parametrize("role", ["unrelated", "duplicate"])
def test_lines_outside_the_case_are_never_counted(lan_case, role):
    """Dòng lương trên sao kê, hoặc bản sao của biên lai, ở cả con số chính thức lẫn tạm tính."""
    extra = make_tx("tx-8", "in", 10_000_000, "09:00", account="0123123123", role=role, confirmed=False)
    for confirmed_only in (True, False):
        damage = compute_damage([*lan_case, extra], confirmed_only=confirmed_only)
        assert damage.net_loss_vnd == 6_440_000
        assert damage.excluded_reasons == {"tx-8": R.NOT_COUNTED}
    assert is_fully_confirmed([*lan_case, extra])


def test_salary_line_wrongly_marked_as_bait_shows_why_review_matters(lan_case):
    """G5: nếu người dùng xác nhận nhầm dòng lương là tính, con số sai. Màn xác nhận phải để mặc định theo bộ đọc."""
    salary = make_tx("tx-8", "in", 10_000_000, "09:00", role="bait_received")
    assert compute_damage([*lan_case, salary]).net_loss_vnd == 0


def test_missing_amount_is_excluded_not_zero():
    txs = [make_tx("tx-1", "out", None, "14:05"), make_tx("tx-2", "out", 300_000, "14:06")]
    damage = compute_damage(txs)
    assert damage.net_loss_vnd == 300_000
    assert damage.excluded_reasons == {"tx-1": R.MISSING_DATA}


def test_net_loss_never_negative():
    txs = [make_tx("tx-1", "out", 200_000, "14:05"), make_tx("tx-2", "in", 260_000, "14:12")]
    assert compute_damage(txs).net_loss_vnd == 0


def test_unconfirmed_account_is_hidden_in_official_breakdown(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48",
                          counterparty_account=field("0555666777", confidence="low", confirmed=False))
    assert compute_damage(lan_case).out_by_counterparty_vnd == {"0987654321": 1_700_000, "unknown": 5_000_000}
    assert compute_damage(lan_case, confirmed_only=False).out_by_counterparty_vnd["0555666777"] == 5_000_000
    assert build_timeline(lan_case).entries[-1].counterparty_account is None


def test_lan_case_timeline_order_and_running_total(lan_case):
    timeline = build_timeline(list(reversed(lan_case)))
    assert [e.transaction_id for e in timeline.entries] == ["tx-1", "tx-2", "tx-3", "tx-4"]
    assert [e.running_net_out_vnd for e in timeline.entries] == [200_000, -60_000, 1_440_000, 6_440_000]
    assert timeline.entries[1].direction == Direction.IN
    assert timeline.untimed_transaction_ids == []


def test_timeline_uses_same_set_as_damage(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", occurred_at=field(at("14:48"), confirmed=False))
    timeline = build_timeline(lan_case)
    damage = compute_damage(lan_case)
    assert timeline.untimed_transaction_ids == ["tx-4"]
    counted = {e.transaction_id for e in timeline.entries} | set(timeline.untimed_transaction_ids)
    assert counted == set(damage.counted_transaction_ids)


def test_timeline_converts_to_vietnam_time():
    tx = make_tx("tx-1", "out", 100_000, None, occurred_at=field(at("14:48").astimezone(timezone.utc)))
    entry = build_timeline([tx]).entries[0]
    assert entry.occurred_at.utcoffset() == timedelta(hours=7)
    assert entry.occurred_at.hour == 14


def test_last_outgoing_at(lan_case):
    assert last_outgoing_at(lan_case, now=at("15:00")) == at("14:48")


def test_last_outgoing_at_ignores_incoming_excluded_and_future():
    txs = [
        make_tx("tx-1", "out", 100_000, "14:00"),
        make_tx("tx-2", "in", 100_000, "15:00"),
        make_tx("tx-3", "out", 100_000, "14:30", role="duplicate"),
        make_tx("tx-4", "out", 100_000, "14:40", occurred_at=field(at("14:40", day=30))),
    ]
    assert last_outgoing_at(txs, now=at("15:10")) == at("14:00")


def test_last_outgoing_at_counts_unknown_direction_by_default():
    txs = [make_tx("tx-1", "out", 100_000, "14:00"), make_tx("tx-2", None, 5_000_000, "14:48")]
    assert last_outgoing_at(txs, now=at("14:50")) == at("14:48")
    assert last_outgoing_at(txs, now=at("14:50"), include_unknown_direction=False) == at("14:00")


def test_last_outgoing_at_is_in_vietnam_time_and_requires_timezone():
    tx = make_tx("tx-1", "out", 100_000, None, occurred_at=field(at("14:00").astimezone(timezone.utc)))
    assert last_outgoing_at([tx], now=at("14:10")).utcoffset() == timedelta(hours=7)
    with pytest.raises(ValueError):
        last_outgoing_at([], now=at("14:00").replace(tzinfo=None))
