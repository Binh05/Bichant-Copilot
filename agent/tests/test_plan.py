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
    assert _by_id(build_plan(txs, now=at("14:20")))["call_bank_hotline:VCB"].title == "Gọi tổng đài Vietcombank"


# --- Kế hoạch của LLM --------------------------------------------------------


def test_model_items_get_code_computed_deadlines(lan_case):
    draft = _draft({"card": "K-06", "urgency": "now"}, {"card": "K-22"})  # K-22 mặc định "later"
    items = _by_id(build_plan(lan_case, now=at("15:00"), draft=draft))
    assert items["lock_vneid"].due_at == at("15:18")
    assert items["lock_vneid"].priority == 1
    assert items["lock_vneid"].source == "model" and items["lock_vneid"].card_id == "K-06"
    assert items["ignore_fake_debt"].due_at is None
    assert items["ignore_fake_debt"].priority == 3


def test_model_cannot_replace_core_tasks(lan_case):
    draft = _draft({"card": "K-01", "urgency": "later"}, {"card": "K-99"})  # không dành cho kế hoạch / không có
    plan = build_plan(lan_case, now=at("15:00"), draft=draft)
    items = _by_id(plan)
    assert items["stop_transfers"].title == "Không chuyển thêm bất kỳ khoản nào"
    assert all(i.source == "core" for i in plan)


def test_model_text_comes_from_the_knowledge_card(lan_case):
    from giovang_agent.knowledge import BY_ID, plan_text

    draft = _draft({"card": "K-06", "title": "Gọi 1900 1234 hoặc 0901234567", "detail": "Vào https://lay-lai.vip"})
    item = _by_id(build_plan(lan_case, now=at("15:00"), draft=draft))["lock_vneid"]
    assert item.title == BY_ID["K-06"].title and item.detail == plan_text(BY_ID["K-06"])
    assert len(item.sources) == 1 and item.sources[0].org.startswith("Công an tỉnh Thái Nguyên")


def test_plan_cards_are_short_enough_to_read_in_a_hurry():
    from giovang_agent.knowledge import PLAN_CARDS, plan_text

    for card in PLAN_CARDS:
        assert len(card.title.split()) <= 10, card.id
        assert len(plan_text(card).split()) <= 35, card.id


def test_sources_carry_a_short_label():
    from giovang_agent.knowledge import source_refs

    refs = source_refs(["K-02", "K-21", "K-63"])
    assert [r.label for r in refs] == ["Ngân hàng Nhà nước", "Bộ Công an", "Công an TP Hà Nội", "MoMo", "MoMo"]
    assert refs[0].org.startswith("Ngân hàng Nhà nước, Vụ Thanh toán")


def test_two_advisers_in_one_article_are_two_sources():
    from giovang_agent.knowledge import source_refs

    # K-07 là lời Hiệu trưởng ĐH Ngân hàng, K-31 là lời chuyên gia Dự án Chống lừa đảo, cùng một bài Tiền Phong.
    labels = [r.label for r in source_refs(["K-07", "K-31"])]
    assert "GS.TS Nguyễn Đức Trung" in labels and "Chuyên gia Dự án Chống lừa đảo" in labels


def test_core_items_carry_sources(lan_case):
    items = _by_id(build_plan(lan_case, now=at("15:00")))
    assert all(i.sources for i in items.values())
    assert "Ngân hàng Nhà nước" in items["call_bank_hotline:VCB"].sources[0].org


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
    draft = _draft({"card": "K-06", "urgency": "now"}, {"card": "K-06", "urgency": "today"})
    plan = build_plan(lan_case, now=at("15:00"), draft=draft)
    assert [i.id for i in plan].count("lock_vneid") == 1


def test_invalid_draft_is_rejected_by_schema():
    with pytest.raises(Exception):
        _draft({"card": "K6", "urgency": "now"})
    with pytest.raises(Exception):
        _draft({"card": "K-06", "urgency": "15:18"})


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
