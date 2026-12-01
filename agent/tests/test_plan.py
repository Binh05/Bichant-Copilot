from datetime import timedelta, timezone

import pytest
from conftest import at, field, make_tx

from giovang_agent.schemas import NarrativeFacts, Situation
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
    assert "Tổng thiệt hại đã xác nhận: 6.440.000đ" in items["call_bank_hotline:VCB"].detail
    assert items["report_police"].priority == 1  # còn trong giờ vàng
    assert "bait_money_note" in items
    assert "list_recipient_accounts" in items
    assert "helper_authorization" not in items
    assert [i.priority for i in plan] == sorted(i.priority for i in plan)


def test_after_golden_window_urgent_due_counts_from_now(lan_case):
    items = _by_id(build_plan(lan_case, now=at("17:00")))
    assert items["call_bank_hotline:VCB"].due_at == at("17:30")
    assert items["report_police"].priority == 2


def test_plan_shows_provisional_damage_until_confirmed(lan_case):
    """Review mục 8: con số đọc cho tổng đài phải ghi rõ là tạm tính."""
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", account="0555666777", confirmed=False)
    detail = _by_id(build_plan(lan_case, now=at("15:00")))["call_bank_hotline:VCB"].detail
    assert "Thiệt hại tạm tính, chưa xác nhận đủ: 6.440.000đ" in detail


def test_plan_damage_ignores_unrelated_lines(lan_case):
    salary = make_tx("tx-8", "in", 10_000_000, "09:00", related=False)
    detail = _by_id(build_plan([*lan_case, salary], now=at("15:00")))["call_bank_hotline:VCB"].detail
    assert "Tổng thiệt hại đã xác nhận: 6.440.000đ" in detail


def test_one_hotline_item_per_bank():
    txs = [
        make_tx("tx-1", "out", 200_000, "14:05", own_bank="VCB"),
        make_tx("tx-2", "out", 300_000, "14:10", own_bank="MOMO"),
    ]
    items = _by_id(build_plan(txs, now=at("14:20")))
    assert {"call_bank_hotline:VCB", "call_bank_hotline:MOMO"} <= items.keys()
    assert {"submit_dispute_form:VCB", "submit_dispute_form:MOMO"} <= items.keys()
    assert Situation.MULTIPLE_BANKS in detect_situations(txs, now=at("14:20"))


@pytest.mark.parametrize("own_bank", [None, "OTHER"])
def test_unknown_bank_still_gets_hotline_item(own_bank):
    txs = [make_tx("tx-1", "out", 200_000, "14:05", own_bank=own_bank)]
    item = _by_id(build_plan(txs, now=at("14:20")))["call_bank_hotline:unknown"]
    assert item.title == "Gọi tổng đài ngân hàng của bạn"


def test_plan_without_transactions_still_has_core_steps():
    items = _by_id(build_plan([], now=at("14:20")))
    assert {"stop_transfers", "keep_evidence", "secure_accounts", "call_bank_hotline:unknown"} <= items.keys()
    assert items["secure_accounts"].due_at == at("14:50")


def test_rebuild_keeps_done_flags_and_shown_deadlines(lan_case):
    first = build_plan(lan_case, now=at("15:00"))
    first = [i.model_copy(update={"done": i.id == "stop_transfers"}) for i in first]

    lan_case.append(make_tx("tx-5", "out", 1_000_000, "14:50", own_bank="MOMO", account="0444555666"))
    second = build_plan(lan_case, now=at("15:10"), previous=first)
    items = _by_id(second)

    assert items["stop_transfers"].done is True
    assert items["call_bank_hotline:VCB"].due_at == at("15:18")  # hạn cũ sớm hơn: giữ nguyên
    assert items["call_bank_hotline:MOMO"].due_at == at("15:20")
    assert second[-1].id == "stop_transfers"


def test_rebuild_pulls_deadline_earlier_with_new_evidence(lan_case):
    """Review blocker 4: ảnh khoản 14:48 tải lên sau khi kế hoạch đã lập."""
    first = build_plan(lan_case[:3], now=at("15:00"))
    assert _by_id(first)["call_bank_hotline:VCB"].due_at == at("15:30")
    second = _by_id(build_plan(lan_case, now=at("15:01"), previous=first))
    assert second["call_bank_hotline:VCB"].due_at == at("15:18")
    assert second["secure_accounts"].due_at == at("15:18")


def test_done_status_survives_when_bank_becomes_known():
    """Review mục 19."""
    unknown = [make_tx("tx-1", "out", 200_000, "14:05", own_bank=None)]
    first = build_plan(unknown, now=at("14:10"))
    first = [i.model_copy(update={"done": i.id == "call_bank_hotline:unknown"}) for i in first]
    known = [make_tx("tx-1", "out", 200_000, "14:05", own_bank="VCB")]
    items = _by_id(build_plan(known, now=at("14:20"), previous=first))
    assert items["call_bank_hotline:VCB"].done is True


def test_unknown_direction_still_triggers_golden_window():
    """Review mục 9: giao dịch 5 triệu 2 phút trước, bộ đọc chưa rõ chiều."""
    txs = [make_tx("tx-1", None, 5_000_000, "14:48", confirmed=False)]
    assert Situation.WITHIN_GOLDEN_WINDOW in detect_situations(txs, now=at("14:50"))
    assert _by_id(build_plan(txs, now=at("14:50")))["secure_accounts"].due_at == at("15:18")


def test_future_time_does_not_create_golden_window():
    """Review mục 10."""
    txs = [make_tx("tx-1", "out", 5_000_000, None, occurred_at=field(at("14:48", day=30), confirmed=False))]
    assert Situation.WITHIN_GOLDEN_WINDOW not in detect_situations(txs, now=at("15:00"))
    assert _by_id(build_plan(txs, now=at("15:00")))["secure_accounts"].due_at == at("15:30")


def test_refund_after_last_transfer_is_not_bait():
    """Review mục 20: khoản ngân hàng hoàn lúc 16:00 không phải lãi mồi."""
    txs = [make_tx("tx-1", "out", 5_000_000, "14:48"), make_tx("tx-2", "in", 5_000_000, "16:00")]
    assert Situation.RECEIVED_BAIT_MONEY not in detect_situations(txs, now=at("16:10"))


def test_golden_window_boundary_matches_urgency():
    """Review mục 21: 30 phút 59 giây là đã hết giờ vàng ở cả hai nơi."""
    from giovang_agent.tools import urgency_score

    last = at("14:00")
    now = last + timedelta(minutes=30, seconds=59)
    txs = [make_tx("tx-1", "out", 100_000, "14:00")]
    assert Situation.WITHIN_GOLDEN_WINDOW not in detect_situations(txs, now=now)
    assert urgency_score(net_loss_vnd=0, last_out_at=last, now=now).factors[0].code == "time_since_last_out"
    exactly = last + timedelta(minutes=30)
    assert Situation.WITHIN_GOLDEN_WINDOW in detect_situations(txs, now=exactly)
    assert urgency_score(net_loss_vnd=0, last_out_at=last, now=exactly).factors[0].code == "golden_window"


def test_due_dates_are_in_vietnam_time():
    now_utc = at("15:00").astimezone(timezone.utc)
    items = _by_id(build_plan([], now=now_utc))
    assert items["secure_accounts"].due_at.utcoffset() == timedelta(hours=7)
    assert items["secure_accounts"].due_at == at("15:30")


def test_build_plan_requires_timezone():
    with pytest.raises(ValueError):
        build_plan([], now=at("15:00").replace(tzinfo=None))


def test_helper_and_second_scam_flags():
    txs = [make_tx("tx-1", "out", 200_000, "14:05")]
    items = _by_id(build_plan(txs, now=at("20:00"), helper_mode=True, second_scam_contact=True))
    assert "helper_authorization" in items
    assert items["beware_recovery_scam"].priority == 1


def test_narrative_facts_shape_the_plan(lan_case):
    narrative = NarrativeFacts(
        scam_type="task", channel="telegram",
        shared_otp_or_password="yes", installed_unknown_app="yes", still_in_contact="yes",
    )
    situations = detect_situations(lan_case, now=at("15:00"), narrative=narrative)
    assert {Situation.CREDENTIALS_SHARED, Situation.REMOTE_APP_INSTALLED, Situation.STILL_IN_CONTACT} <= set(situations)
    plan = build_plan(lan_case, now=at("15:00"), narrative=narrative)
    items = _by_id(plan)
    assert items["lock_exposed_access"].priority == 1
    assert items["lock_exposed_access"].due_at == at("15:18")
    assert items["remove_remote_app"].priority == 1
    assert "stop_replying" in items
    # Gỡ ứng dụng điều khiển từ xa phải đứng đầu nhóm việc gấp cùng hạn.
    assert plan.index(items["remove_remote_app"]) < plan.index(items["call_bank_hotline:VCB"])


def test_unknown_narrative_adds_nothing(lan_case):
    plain = build_plan(lan_case, now=at("15:00"))
    with_unknown = build_plan(lan_case, now=at("15:00"), narrative=NarrativeFacts())
    assert [i.id for i in plain] == [i.id for i in with_unknown]
