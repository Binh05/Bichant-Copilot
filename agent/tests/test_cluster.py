"""Gom cụm tham chiếu và tóm tắt cụm (F-11, F-12). Không gọi mạng."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from giovang_agent.cluster import CLUSTER_TOOL, cluster_facts, group_cases, summarize_cluster
from giovang_agent.llm import Budget, FakeClient, LLMThrottled, tool_reply

CASES = Path(__file__).parent.parent / "eval" / "cases"
MODEL = "deepseek-v4.1-flash"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("GIOVANG_MODEL_ID_DEEPSEEK_V4_1_FLASH", "test-deepseek")
    monkeypatch.setenv("GIOVANG_USAGE_LOG", str(tmp_path / "usage.jsonl"))


@pytest.fixture(scope="module")
def data():
    cases = [json.loads(line) for line in (CASES / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    gold = json.loads((CASES / "clusters.json").read_text(encoding="utf-8"))
    return cases, gold, datetime.fromisoformat(gold["now"])


@pytest.fixture(scope="module")
def lan_cluster(data):
    cases, _, _ = data
    return next(cl for cl in group_cases(cases) if any(c.case_id == "case-lan" for c in cl.cases))


def test_reference_grouping_matches_planted_clusters(data):
    cases, gold, _ = data
    assert len(cases) == 200
    found = sorted(sorted(c.case_id for c in cl.cases) for cl in group_cases(cases))
    assert found == sorted(sorted(ids) for ids in gold["clusters"].values())


def test_lan_cluster_facts(lan_cluster, data):
    _, _, now = data
    facts = cluster_facts(lan_cluster, now=now)
    assert facts.case_count == 3
    lan = next(c for c in lan_cluster.cases if c.case_id == "case-lan")
    assert lan.net_loss_vnd == 6_440_000
    assert facts.total_loss_vnd == sum(c.net_loss_vnd for c in lan_cluster.cases)
    assert facts.cases_in_golden_window == 2  # chị Lan (12 phút) và case-lan-3 (20 phút)
    assert "MBB" in facts.receiving_banks


def test_summary_written_by_model_and_identifiers_copied_by_code(lan_cluster, data, tmp_path):
    _, _, now = data
    facts = cluster_facts(lan_cluster, now=now)
    draft = {
        "summary": [f"Cụm gồm {facts.case_count} vụ lừa làm nhiệm vụ qua Telegram, tổng thiệt hại "
                    f"{facts.total_loss_vnd:,} đồng.".replace(",", ".")],
        "request_paragraphs": ["Các tài khoản dưới đây nhận tiền trong nhiều vụ được báo cáo, đề nghị xem xét."],
    }
    fake = FakeClient(tool_reply(CLUSTER_TOOL, draft))
    summary, warnings = summarize_cluster(fake, lan_cluster, now=now, model=MODEL,
                                          budget=Budget(daily_usd=1, log_path=tmp_path / "u.jsonl"))
    assert warnings == [] and summary.source == "model" and not summary.approved
    sent = json.dumps(fake.last_request.messages, ensure_ascii=False)
    assert "0555666777" not in sent and "0901234567" not in sent and "case-lan" not in sent
    mbb = next(r for r in summary.requests if r.to_bank and r.to_bank.value == "MBB")
    assert "0555666777" in [i.value for i in mbb.identifiers]
    tcb = next(r for r in summary.requests if r.to_bank and r.to_bank.value == "TCB")
    assert "0987654321" in [i.value for i in tcb.identifiers]  # chỉ chị Lan dùng, vẫn có trong đề nghị
    assert mbb.paragraphs[0] == "Kính gửi: Ngân hàng MBB"


@pytest.mark.parametrize("bad", ["Cụm có 3 vụ, tổng thiệt hại 99.000.000 đồng, cần xử lý ngay.",
                                 "Liên hệ đối tượng qua số 0987111222 để xác minh thêm thông tin."])
def test_invented_numbers_fall_back_to_template(lan_cluster, data, tmp_path, bad):
    _, _, now = data
    fake = FakeClient(tool_reply(CLUSTER_TOOL, {"summary": [bad], "request_paragraphs": [bad]}))
    summary, warnings = summarize_cluster(fake, lan_cluster, now=now, model=MODEL,
                                          budget=Budget(daily_usd=1, log_path=tmp_path / "u.jsonl"))
    assert summary.source == "template" and warnings[0].startswith("cluster_rejected")


def test_model_error_uses_template(lan_cluster, data, tmp_path):
    _, _, now = data
    fake = FakeClient(LLMThrottled("429"), LLMThrottled("429"))
    summary, warnings = summarize_cluster(fake, lan_cluster, now=now, model=MODEL,
                                          budget=Budget(daily_usd=1, log_path=tmp_path / "u.jsonl"))
    assert summary.source == "template" and summary.summary and warnings == ["cluster_model_error:throttled"]



def test_each_receiving_account_goes_to_its_own_bank(data):
    cases, _, now = data
    phishing = next(cl for cl in group_cases(cases) if cl.cases[0].case_id.startswith("case-phish"))
    summary, _ = summarize_cluster(None, phishing, now=now)
    assert "giả danh ngân hàng" in summary.summary[0]
    accounts = [link for link in phishing.links if link.kind.value == "account"]
    assert len(accounts) == 4
    for link in accounts:
        request = next(r for r in summary.requests if r.to_bank == link.bank)
        assert link in request.identifiers
    shared = next(link for link in phishing.links if link.kind.value == "link")
    assert all(shared in r.identifiers for r in summary.requests)
