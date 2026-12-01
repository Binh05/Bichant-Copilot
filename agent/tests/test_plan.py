from datetime import timedelta, timezone

import pytest
from conftest import at, field, make_tx

from giovang_agent.schemas import PlanDraft
from giovang_agent.tools import build_plan, case_facts, sanitize_text


def _by_id(items):
    return {item.id: item for item in items}


def _draft(*items):
    return PlanDraft.model_validate({"items": list(items)})


# --- Dữ kiện cho LLM ---------------------------------------------------------


def test_lan_case_facts(lan_case):
    facts = case_facts(lan_case, now=at("15:00"))
    assert facts.minutes_since_last_transfer == 12
    assert facts.within_golden_window is True
    assert facts.transfer_count == 3
    assert facts.recipient_account_count == 2
    assert facts.own_banks == ["VCB"]
    assert facts.received_money_before_last_transfer is True
    assert facts.provisional_loss_vnd == 6_440_000
    assert facts.confirmed_loss_vnd == 6_440_000


def test_facts_without_confirmation_have_no_official_loss(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", confirmed=False)
    facts = case_facts(lan_case, now=at("15:00"))
    assert facts.confirmed_loss_vnd is None
    assert facts.provisional_loss_vnd == 6_440_000


def test_refund_after_last_transfer_is_not_bait():
    txs = [make_tx("tx-1", "out", 5_000_000, "14:48"), make_tx("tx-2", "in", 5_000_000, "16:00")]
    assert case_facts(txs, now=at("16:10")).received_money_before_last_transfer is False


def test_unknown_direction_still_triggers_golden_window():
    txs = [make_tx("tx-1", None, 5_000_000, "14:48", confirmed=False)]
    assert case_facts(txs, now=at("14:50")).within_golden_window is True


def test_future_time_does_not_create_golden_window():
    txs = [make_tx("tx-1", "out", 5_000_000, None, occurred_at=field(at("14:48", day=30), confirmed=False))]
    assert case_facts(txs, now=at("15:00")).within_golden_window is False


# --- Việc bắt buộc khi không có LLM -----------------------------------------


def test_core_plan_without_model(lan_case):
    plan = build_plan(lan_case, now=at("15:00"))
    items = _by_id(plan)
    assert set(items) == {"stop_transfers", "call_bank_hotline:VCB", "keep_evidence", "report_police"}
    assert all(i.source == "core" for i in plan)
    assert items["call_bank_hotline:VCB"].due_at == at("15:18")
    assert "Tổng thiệt hại đã xác nhận: 6.440.000đ" in items["call_bank_hotline:VCB"].detail
    assert items["report_police"].priority == 1  # còn trong giờ vàng


def test_after_golden_window(lan_case):
    items = _by_id(build_plan(lan_case, now=at("17:00")))
    assert items["call_bank_hotline:VCB"].due_at == at("17:30")
    assert items["report_police"].priority == 2
    assert items["report_police"].due_at == at("17:00") + timedelta(hours=24)


def test_provisional_damage_is_labelled(lan_case):
    lan_case[3] = make_tx("tx-4", "out", 5_000_000, "14:48", confirmed=False)
    detail = _by_id(build_plan(lan_case, now=at("15:00")))["call_bank_hotline:VCB"].detail
    assert "Thiệt hại tạm tính, chưa xác nhận đủ: 6.440.000đ" in detail


def test_one_hotline_per_bank_and_unknown_bank():
    txs = [make_tx("tx-1", "out", 200_000, "14:05", own_bank="VCB"), make_tx("tx-2", "out", 300_000, "14:10", own_bank="MOMO")]
    assert {"call_bank_hotline:VCB", "call_bank_hotline:MOMO"} <= _by_id(build_plan(txs, now=at("14:20"))).keys()
    unknown = _by_id(build_plan([make_tx("tx-1", "out", 1, "14:05", own_bank="OTHER")], now=at("14:20")))
    assert unknown["call_bank_hotline:unknown"].title == "Gọi tổng đài ngân hàng của bạn"


# --- Kế hoạch của LLM --------------------------------------------------------


def test_model_items_get_code_computed_deadlines(lan_case):
    draft = _draft(
        {"code": "remove_remote_app", "title": "Ngắt mạng và gỡ ứng dụng lạ", "detail": "Tắt wifi.", "urgency": "now"},
        {"code": "report_platform", "title": "Báo cáo tài khoản Telegram", "urgency": "later"},
    )
    items = _by_id(build_plan(lan_case, now=at("15:00"), draft=draft))
    assert items["remove_remote_app"].due_at == at("15:18")
    assert items["remove_remote_app"].priority == 1
    assert items["remove_remote_app"].source == "model"
    assert items["report_platform"].due_at is None
    assert items["report_platform"].priority == 3


def test_model_cannot_replace_core_tasks(lan_case):
    draft = _draft({"code": "stop_transfers", "title": "Cứ chuyển tiếp đi", "urgency": "later"})
    items = _by_id(build_plan(lan_case, now=at("15:00"), draft=draft))
    assert items["stop_transfers"].title == "Không chuyển thêm bất kỳ khoản nào"
    assert items["stop_transfers"].source == "core"


def test_model_invented_numbers_and_links_are_removed(lan_case):
    draft = _draft({
        "code": "call_support",
        "title": "Gọi 1900 1234 hoặc 0901234567",
        "detail": "Vào https://ho-tro-lay-lai-tien.vip, hoặc chuyển vào tk 0123456789. Xem bit.ly/abc",
        "urgency": "today",
    })
    item = _by_id(build_plan(lan_case, now=at("15:00"), draft=draft))["call_support"]
    for leaked in ("1900", "0901234567", "https", "0123456789", "bit.ly"):
        assert leaked not in item.title + item.detail
    assert "[đã ẩn]" in item.title


@pytest.mark.parametrize(
    "text",
    [
        "Gọi ngân hàng trước 15:18",
        "Chuẩn bị 2 bản sao CCCD",
        "Thiệt hại 6.440.000đ",
        "Đổi mật khẩu ứng dụng",
        "Đến công an TP.HCM hoặc nơi cư trú",
        "Giữ lại 3 ảnh chụp màn hình",
    ],
)
def test_sanitizer_keeps_ordinary_text(text):
    assert sanitize_text(text) == text


def test_duplicate_model_items_are_dropped(lan_case):
    draft = _draft({"code": "change_password", "title": "Đổi mật khẩu", "urgency": "now"},
                   {"code": "change_password", "title": "Đổi mật khẩu lần nữa", "urgency": "now"})
    plan = build_plan(lan_case, now=at("15:00"), draft=draft)
    assert [i.id for i in plan].count("change_password") == 1


def test_bank_specific_model_item(lan_case):
    draft = _draft({"code": "submit_dispute_form", "title": "Nộp đơn tra soát", "urgency": "today", "bank": "VCB"})
    assert "submit_dispute_form:VCB" in _by_id(build_plan(lan_case, now=at("15:00"), draft=draft))


def test_invalid_draft_is_rejected_by_schema():
    with pytest.raises(Exception):
        _draft({"code": "Bad Code!", "title": "x", "urgency": "now"})
    with pytest.raises(Exception):
        _draft({"code": "ok_code", "title": "Gọi ngay", "urgency": "15:18"})


# --- Lập lại kế hoạch --------------------------------------------------------


def test_rebuild_keeps_done_flags_and_pulls_deadline_earlier(lan_case):
    first = build_plan(lan_case[:3], now=at("15:00"))
    assert _by_id(first)["call_bank_hotline:VCB"].due_at == at("15:30")
    first = [i.model_copy(update={"done": i.id == "stop_transfers"}) for i in first]
    second = build_plan(lan_case, now=at("15:01"), previous=first)
    items = _by_id(second)
    assert items["call_bank_hotline:VCB"].due_at == at("15:18")
    assert items["stop_transfers"].done is True
    assert second[-1].id == "stop_transfers"


def test_rebuild_never_pushes_deadline_later(lan_case):
    first = build_plan(lan_case, now=at("15:00"))
    later = _by_id(build_plan(lan_case, now=at("15:40"), previous=first))
    assert later["call_bank_hotline:VCB"].due_at == at("15:18")


def test_done_status_survives_when_bank_becomes_known():
    first = build_plan([make_tx("tx-1", "out", 200_000, "14:05", own_bank=None)], now=at("14:10"))
    first = [i.model_copy(update={"done": i.id == "call_bank_hotline:unknown"}) for i in first]
    items = _by_id(build_plan([make_tx("tx-1", "out", 200_000, "14:05", own_bank="VCB")], now=at("14:20"), previous=first))
    assert items["call_bank_hotline:VCB"].done is True


def test_due_dates_are_in_vietnam_time_even_from_old_utc_items(lan_case):
    first = build_plan(lan_case, now=at("15:00").astimezone(timezone.utc))
    assert all(i.due_at is None or i.due_at.utcoffset() == timedelta(hours=7) for i in first)
    utc_items = [i.model_copy(update={"due_at": i.due_at.astimezone(timezone.utc) if i.due_at else None}) for i in first]
    again = build_plan(lan_case, now=at("15:05"), previous=utc_items)
    assert all(i.due_at is None or i.due_at.utcoffset() == timedelta(hours=7) for i in again)


def test_build_plan_requires_timezone():
    with pytest.raises(ValueError):
        build_plan([], now=at("15:00").replace(tzinfo=None))
