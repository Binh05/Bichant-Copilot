from conftest import at, field, make_tx

from giovang_agent.schemas import Direction
from giovang_agent.tools import build_timeline, compute_damage, last_outgoing_at


def test_lan_case_damage(lan_case):
    damage = compute_damage(lan_case)
    assert damage.total_out_vnd == 6_700_000
    assert damage.total_in_vnd == 260_000
    assert damage.net_loss_vnd == 6_440_000
    assert damage.excluded_transaction_ids == []
    assert damage.out_by_counterparty_vnd == {"0987654321": 1_700_000, "0555666777": 5_000_000}


def test_unconfirmed_amount_not_counted_by_default(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", confirmed=False)
    damage = compute_damage(lan_case)
    assert damage.net_loss_vnd == 1_440_000
    assert damage.excluded_transaction_ids == ["tx-4"]
    assert compute_damage(lan_case, confirmed_only=False).net_loss_vnd == 6_440_000


def test_missing_amount_is_excluded_not_zero():
    txs = [make_tx("tx-1", "out", None, "14:05"), make_tx("tx-2", "out", 300_000, "14:06")]
    damage = compute_damage(txs)
    assert damage.net_loss_vnd == 300_000
    assert damage.excluded_transaction_ids == ["tx-1"]


def test_net_loss_never_negative():
    txs = [make_tx("tx-1", "out", 200_000, "14:05"), make_tx("tx-2", "in", 260_000, "14:12")]
    assert compute_damage(txs).net_loss_vnd == 0


def test_lan_case_timeline_order_and_running_total(lan_case):
    timeline = build_timeline(list(reversed(lan_case)))
    assert [e.transaction_id for e in timeline] == ["tx-1", "tx-2", "tx-3", "tx-4"]
    assert [e.running_net_out_vnd for e in timeline] == [200_000, -60_000, 1_440_000, 6_440_000]
    assert timeline[1].direction == Direction.IN


def test_timeline_skips_missing_time(lan_case):
    lan_case[0] = make_tx("tx-1", "out", 200_000, None)
    assert [e.transaction_id for e in build_timeline(lan_case)] == ["tx-2", "tx-3", "tx-4"]


def test_last_outgoing_at(lan_case):
    assert last_outgoing_at(lan_case) == at("14:48")


def test_last_outgoing_at_ignores_incoming():
    txs = [
        make_tx("tx-1", "out", 100_000, "14:00"),
        make_tx("tx-2", "in", 100_000, "15:00", occurred_at=field(at("15:00"))),
    ]
    assert last_outgoing_at(txs) == at("14:00")
