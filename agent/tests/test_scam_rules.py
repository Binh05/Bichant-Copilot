import json
import unicodedata
from pathlib import Path

import pytest

from giovang_agent.schemas import RiskLevel
from giovang_agent.tools import evaluate_rules, match_rules
from giovang_agent.tools.scam_rules import normalize_with_map

MESSAGES = Path(__file__).resolve().parents[1] / "eval" / "messages.jsonl"
ROWS = [json.loads(line) for line in MESSAGES.read_text(encoding="utf-8").splitlines() if line.strip()]


@pytest.mark.parametrize("row", ROWS, ids=[r["text"][:40] for r in ROWS])
def test_message_set(row):
    verdict = evaluate_rules(row["text"])
    assert verdict.risk == row["expected"], verdict.hits
    if row["expected"] == "high" and "category" in row:
        assert row["category"] in verdict.categories


def test_message_set_has_both_sides():
    expected = [r["expected"] for r in ROWS]
    assert expected.count("high") >= 20
    assert expected.count("low") >= 20


def test_decomposed_unicode_input_is_matched():
    text = unicodedata.normalize("NFD", "Chị cần nộp 12 triệu để rút tiền")
    assert evaluate_rules(text).risk == RiskLevel.HIGH


def test_hit_span_points_into_original_text():
    text = "Xin chào.  Chị cần NỘP 12 triệu để RÚT tiền nhé"
    hit = next(h for h in match_rules(text) if h.rule_id == "wf_pay_to_withdraw")
    assert text[hit.start:hit.end] == hit.matched_text
    assert hit.matched_text.startswith("NỘP")
    assert hit.matched_text.endswith("RÚT")


def test_span_is_correct_with_invisible_characters():
    text = "Chị cần n\u200bộp 12 triệu để r\u200bút tiền"
    hit = next(h for h in match_rules(text) if h.rule_id == "wf_pay_to_withdraw")
    assert text[hit.start:hit.end] == hit.matched_text
    assert hit.matched_text.startswith("n")


def test_normalize_keeps_newlines_and_drops_invisible():
    normalized, index_map = normalize_with_map("Đường   dây \t NÓNG\r\n\n\n\nso\u200b 1")
    assert normalized == "duong day nong\n\nso 1"
    assert len(index_map) == len(normalized)


def test_rules_do_not_cross_messages():
    """Review mục 17: hai tin nhắn khác nhau không được ghép thành một câu đòi tiền."""
    assert evaluate_rules("Con chuyển tiền học phí chưa?\nDạ để mai con rút").risk == RiskLevel.LOW


def test_warning_text_is_flagged_and_capped():
    verdict = evaluate_rules("Ai nhắn chuyển nhầm rồi đòi hoàn sang tài khoản khác thì đó là lừa đảo")
    assert verdict.risk == RiskLevel.MEDIUM
    assert verdict.warning_context is True


def test_scammer_using_warning_words_stays_high():
    verdict = evaluate_rules("Cảnh báo: tài khoản bị khóa, nộp phí mở khóa 2 triệu ngay")
    assert verdict.risk == RiskLevel.HIGH
    assert verdict.warning_context is False


def test_empty_and_whitespace():
    assert evaluate_rules("").risk == RiskLevel.LOW
    assert evaluate_rules(" \n\t ").risk == RiskLevel.LOW
