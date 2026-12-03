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



def _backend_cluster(*links):
    from giovang_agent.schemas import Cluster

    return Cluster.model_validate({
        "cluster_id": "cl-anchor",
        "cases": [
            {"case_id": "c1", "reported_at": "2026-11-29T14:00:00+07:00", "net_loss_vnd": 6_440_000, "transfer_count": 3},
            {"case_id": "c2", "reported_at": "2026-11-29T14:30:00+07:00", "net_loss_vnd": 2_000_000, "transfer_count": 1},
        ],
        "links": list(links),
    })


def test_backend_refs_reach_requests_but_not_the_model(tmp_path):
    ref = "11111111-2222-3333-4444-555555555555"
    cluster = _backend_cluster(
        {"kind": "account", "value": "VCB •••• 1234", "bank": "VCB", "case_ids": ["c1", "c2"], "ref": ref},
        {"kind": "phone", "value": "09••••5678", "case_ids": ["c2"], "ref": "phone-ref"},
    )
    body = "Các tài khoản dưới đây nhận tiền trong 2 vụ được báo cáo, đề nghị quý ngân hàng xem xét."
    draft = {"summary": ["Cụm gồm 2 vụ, tổng thiệt hại 8.440.000 đồng, cần xem xét sớm."], "request_paragraphs": [body]}
    fake = FakeClient(tool_reply(CLUSTER_TOOL, draft))
    summary, warnings = summarize_cluster(fake, cluster, now=datetime.fromisoformat("2026-11-29T15:00:00+07:00"),
                                          model=MODEL, budget=Budget(daily_usd=1, log_path=tmp_path / "u.jsonl"))
    assert warnings == [] and summary.source == "model"
    assert summary.request_paragraphs == [body]
    [request] = summary.requests
    assert [i.ref for i in request.identifiers] == [ref, "phone-ref"]
    sent = json.dumps(fake.last_request.model_dump(mode="json"), ensure_ascii=False)
    assert ref not in sent and "phone-ref" not in sent and "1234" not in sent


def test_template_keeps_request_paragraphs_without_accounts():
    cluster = _backend_cluster({"kind": "phone", "value": "09••••5678", "case_ids": ["c1", "c2"]})
    summary, _ = summarize_cluster(None, cluster, now=datetime.fromisoformat("2026-11-29T15:00:00+07:00"))
    assert summary.source == "template" and summary.requests == []
    assert summary.request_paragraphs and all("Đề nghị" in p for p in summary.request_paragraphs)
    assert cluster.links[0].ref is None


def _case(cid, transfers=(), contacts=()):
    return {"case_id": cid, "reported_at": "2026-11-29T15:00:00+07:00", "last_transfer_at": None,
            "transfers": [{"amount_vnd": 1_000_000, "account": a, "bank": b} for a, b in transfers],
            "contacts": [{"kind": k, "value": v} for k, v in contacts]}


def test_identifiers_are_normalized_by_kind():
    cases = [
        _case("a", contacts=[("phone", "+84 912 345 678"), ("link", "https://www.Lua-Dao.example/Ab/")]),
        _case("b", contacts=[("phone", "0912345678")]),
        _case("c", contacts=[("link", "lua-dao.example/Ab"), ("handle", "@CSKH_01")]),
        _case("d", contacts=[("handle", "cskh_01"), ("link", "bit.ly/AbC12")]),
        _case("e", contacts=[("link", "bit.ly/abc12")]),
        _case("f", transfers=[("0912345678", "MOMO")]),
    ]
    groups = sorted(sorted(c.case_id for c in cl.cases) for cl in group_cases(cases))
    assert groups == [["a", "b", "c", "d", "f"]]  # e: đường dẫn khác hoa thường là link khác
    links = {l.value for l in group_cases(cases)[0].links}
    assert "+84 912 345 678" in links or "0912345678" in links


def test_same_account_number_at_two_banks_reaches_both():
    cases = [_case("a", transfers=[("0123456789", "MBB")]), _case("b", transfers=[("0123456789", "VPB")])]
    cl = group_cases(cases)[0]
    summary, _ = summarize_cluster(None, cl, now=datetime.fromisoformat("2026-11-29T17:00:00+07:00"))
    assert sorted(r.to_bank.value for r in summary.requests) == ["MBB", "VPB"]


def test_large_cluster_does_not_break_grouping():
    cases = [_case(f"c{i}", transfers=[(f"01{i:08d}", "ACB")], contacts=[("phone", "0900000001"), ("link", f"x{i}.example")])
             for i in range(400)]
    cases.append(_case("solo-1", contacts=[("phone", "0900000002")]))
    cases.append(_case("solo-2", contacts=[("phone", "0900000002")]))
    sizes = sorted(len(cl.cases) for cl in group_cases(cases))
    assert sizes == [2, 400]



def test_lan_times_match_images(data):
    cases, _, now = data
    lan = next(c for c in cases if c["case_id"] == "case-lan")
    assert [t["occurred_at"][11:16] for t in lan["transfers"]] == ["14:05", "14:20", "14:48"]
    assert now.hour == 15


def test_case_from_state_joins_the_lan_cluster(data):
    from conftest import lan_case as _unused  # noqa: F401
    from giovang_agent.cluster import case_from_state
    from giovang_agent.schemas import CaseState
    from conftest import make_tx, at

    cases, _, now = data
    txs = [make_tx("tx-1", "out", 900_000, "14:50", account="0555666777", bank="MBB")]
    state = CaseState(case_id="case-judge", created_at=at("14:55"), consent_at=at("14:55"), transactions=txs)
    joined = group_cases([*cases, case_from_state(state)])
    lan = next(cl for cl in joined if any(c.case_id == "case-lan" for c in cl.cases))
    assert "case-judge" in {c.case_id for c in lan.cases}
