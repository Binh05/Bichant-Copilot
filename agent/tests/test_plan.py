from conftest import at, make_tx

from giovang_agent.schemas import Situation
from giovang_agent.tools import build_plan, detect_situations


def _by_id(items):
    return {item.id: item for item in items}


def test_lan_case_situations_at_15_00(lan_case):
    assert detect_situations(lan_case, now=at("15:00")) == [
        Situation.WITHIN_GOLDEN_WINDOW,
        Situation.RECEIVED_BAIT_MONEY,
        Situation.MULTIPLE_RECIPIENT_ACCOUNTS,
    ]


def test_lan_case_plan_within_golden_window(lan_case):
    plan = build_plan(lan_case, now=at("15:00"))
    items = _by_id(plan)

    # Hạn gấp tính từ lần chuyển cuối 14:48, không phải từ lúc mở app.
    assert items["call_bank_hotline:VCB"].due_at == at("15:18")
    assert items["secure_accounts"].due_at == at("15:18")
    assert "6.440.000đ" in items["call_bank_hotline:VCB"].detail
    # Còn trong giờ vàng: trình báo công an được nâng lên gấp.
    assert items["report_police"].priority == 1
    assert "bait_money_note" in items
    assert "list_recipient_accounts" in items
    assert "helper_authorization" not in items
    # Việc gấp đứng trước.
    assert [i.priority for i in plan] == sorted(i.priority for i in plan)


def test_after_golden_window_urgent_due_counts_from_now(lan_case):
    items = _by_id(build_plan(lan_case, now=at("17:00")))
    assert items["call_bank_hotline:VCB"].due_at == at("17:30")
    assert items["report_police"].priority == 2


def test_one_hotline_item_per_bank():
    txs = [
        make_tx("tx-1", "out", 200_000, "14:05", own_bank="VCB"),
        make_tx("tx-2", "out", 300_000, "14:10", own_bank="MOMO"),
    ]
    items = _by_id(build_plan(txs, now=at("14:20")))
    assert {"call_bank_hotline:VCB", "call_bank_hotline:MOMO"} <= items.keys()
    assert {"submit_dispute_form:VCB", "submit_dispute_form:MOMO"} <= items.keys()
    assert Situation.MULTIPLE_BANKS in detect_situations(txs, now=at("14:20"))


def test_unknown_bank_still_gets_hotline_item():
    txs = [make_tx("tx-1", "out", 200_000, "14:05", own_bank=None)]
    item = _by_id(build_plan(txs, now=at("14:20")))["call_bank_hotline:unknown"]
    assert item.title == "Gọi tổng đài ngân hàng của bạn"


def test_plan_without_transactions_still_has_core_steps():
    items = _by_id(build_plan([], now=at("14:20")))
    assert {"stop_transfers", "keep_evidence", "secure_accounts", "call_bank_hotline:unknown"} <= items.keys()
    assert items["secure_accounts"].due_at == at("14:50")


def test_rebuild_keeps_done_flags_and_shown_deadlines(lan_case):
    first = build_plan(lan_case, now=at("15:00"))
    first = [i.model_copy(update={"done": i.id == "stop_transfers"}) for i in first]

    # Có chứng cứ mới lúc 15:10: thêm một giao dịch từ ngân hàng khác.
    lan_case.append(make_tx("tx-5", "out", 1_000_000, "14:50", own_bank="MOMO"))
    second = build_plan(lan_case, now=at("15:10"), previous=first)
    items = _by_id(second)

    assert items["stop_transfers"].done is True
    assert items["call_bank_hotline:VCB"].due_at == at("15:18")  # hạn cũ giữ nguyên
    assert items["call_bank_hotline:MOMO"].due_at == at("15:20")  # việc mới: tính từ 14:50
    assert second[-1].id == "stop_transfers"  # việc đã xong xuống cuối


def test_helper_and_second_scam_flags():
    txs = [make_tx("tx-1", "out", 200_000, "14:05")]
    items = _by_id(build_plan(txs, now=at("20:00"), helper_mode=True, second_scam_contact=True))
    assert "helper_authorization" in items
    assert items["beware_recovery_scam"].priority == 1
