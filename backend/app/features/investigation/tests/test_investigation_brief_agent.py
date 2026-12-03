import json
import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from giovang_agent.cluster import CLUSTER_TOOL
from giovang_agent.llm import Budget, FakeClient, LLMThrottled, tool_reply

from app.features.investigation.domain.brief import (
    BriefCase,
    BriefCluster,
    BriefDraft,
    BriefFacts,
    BriefLink,
    brief_text,
    link_case_ids,
    outgoing_transfers,
    render_coordination_draft,
    render_summary,
)
from app.features.investigation.infrastructure.agent_brief import (
    LibraryBriefDrafter,
    library_bank,
    library_cluster,
)
from app.features.investigation.tests.fakes import World, build_world, uid
from app.features.investigation.tests.support import (
    APPEAL_TOKEN,
    CONSOLE_TOKEN,
    RISK_TOKEN,
    bearer,
    build_client,
    data_of,
    error_code,
)

MODEL_ID_ENV = "GIOVANG_MODEL_ID_GPT_6_1_TERRA"
SUMMARY = [
    "Nhóm có 2 vụ dùng chung tài khoản nhận, tổng thiệt hại đã xác nhận 8.440.000 đồng.",
    "Vụ lớn nhất thiệt hại 6.440.000 đồng, nên được xem xét trước các nhóm khác.",
]
REQUEST_BODY = (
    "Tài khoản dưới đây đã nhận tiền trong 2 vụ được người dùng báo cáo. "
    "Đề nghị quý ngân hàng xem xét và cân nhắc tạm giữ số dư còn lại theo quy trình."
)
GOOD_DRAFT = {"summary": SUMMARY, "request_paragraphs": [REQUEST_BODY]}
BRIEF_KEYS = {
    "component_version",
    "facts",
    "summary",
    "coordination_draft",
    "requires_staff_review",
    "paragraphs",
    "requests",
    "drafted_by",
}
CODE_FACTS = {"case_count": 2, "total_confirmed_loss_vnd": 8_440_000, "common_entity_count": 1}


@pytest.fixture(autouse=True)
def model_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GIOVANG_AGENT_MODEL", raising=False)
    monkeypatch.setenv(MODEL_ID_ENV, "test-model")


def cluster_world() -> tuple[World, dict[str, Any]]:
    world = build_world()
    account = world.casework.add_entity(1, "VCB •••• 1234")
    phone = world.casework.add_entity(2, "09••••5678", "phone")
    bait = world.casework.add_entity(3, "ACB •••• 9999")
    first = world.casework.add_case(1, outgoing=6_700_000, incoming=260_000, links={account: ("recipient",)})
    second = world.casework.add_case(
        2,
        outgoing=2_000_000,
        links={account: ("recipient",), phone: ("contact",), bait: ("sender",)},
    )
    return world, {"account": account, "phone": phone, "bait": bait, "a": first, "b": second}


def use_model(world: World, fake: FakeClient, tmp_path: Path, timeout_seconds: int = 45) -> None:
    drafter = LibraryBriefDrafter(
        client_factory=lambda: fake,
        budget_factory=lambda: Budget(daily_usd=1, log_path=tmp_path / "usage.jsonl"),
        timeout_seconds=timeout_seconds,
    )
    world.runtime = replace(world.runtime, drafter=drafter)


def version_of(world: World, case_id: Any) -> str:
    response = build_client(world).get(f"/api/v1/console/cases/{case_id}/component", headers=bearer())
    return data_of(response)["component_version"]


def post_brief(world: World, case_id: Any, version: str, token: str | None = None):
    headers = bearer(token) if token else bearer()
    return build_client(world).post(
        f"/api/v1/console/cases/{case_id}/component/brief",
        json={"component_version": version},
        headers=headers,
    )


def request_text(fake: FakeClient) -> str:
    return json.dumps([request.model_dump(mode="json") for request in fake.requests], ensure_ascii=False)


def test_model_draft_is_used_and_numbers_come_from_code(tmp_path: Path) -> None:
    world, ref = cluster_world()
    fake = FakeClient(tool_reply(CLUSTER_TOOL, GOOD_DRAFT))
    use_model(world, fake, tmp_path)
    data = data_of(post_brief(world, ref["a"], version_of(world, ref["a"])))
    assert set(data) == BRIEF_KEYS
    assert fake.calls == 1
    assert data["drafted_by"] == "ai"
    assert data["facts"] == CODE_FACTS
    assert data["requires_staff_review"] is True
    assert data["paragraphs"] == SUMMARY
    assert data["summary"] == "\n\n".join(SUMMARY)
    assert data["coordination_draft"] == REQUEST_BODY
    [request] = data["requests"]
    assert request["to_bank"] == "VCB"
    assert request["paragraphs"][0] == "Kính gửi: Ngân hàng VCB"
    assert REQUEST_BODY in request["paragraphs"]
    assert request["identifiers"] == [
        {"entity_id": str(ref["account"]), "entity_type": "bank_account", "masked_value": "VCB •••• 1234"},
        {"entity_id": str(ref["phone"]), "entity_type": "phone", "masked_value": "09••••5678"},
    ]


def test_model_never_sees_identifiers_case_ids_or_masked_values(tmp_path: Path) -> None:
    world, ref = cluster_world()
    fake = FakeClient(tool_reply(CLUSTER_TOOL, GOOD_DRAFT))
    use_model(world, fake, tmp_path)
    data_of(post_brief(world, ref["a"], version_of(world, ref["a"])))
    sent = request_text(fake)
    for value in (ref["account"], ref["phone"], ref["bait"], ref["a"], ref["b"]):
        assert str(value) not in sent and value.hex not in sent
    for marker in ("1234", "5678", "9999", "VCB •", "09••"):
        assert marker not in sent


def test_model_failure_falls_back_to_the_code_template(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    world, ref = cluster_world()
    fake = FakeClient(*(LLMThrottled("429") for _ in range(6)))
    use_model(world, fake, tmp_path)
    with caplog.at_level(logging.WARNING, logger="app.investigation"):
        data = data_of(post_brief(world, ref["a"], version_of(world, ref["a"])))
    assert fake.calls >= 1
    facts = BriefFacts(case_count=2, total_confirmed_loss_vnd=8_440_000, common_entity_count=1)
    assert data["drafted_by"] == "template"
    assert data["facts"] == CODE_FACTS
    assert data["summary"] == render_summary(facts)
    assert data["paragraphs"] == [data["summary"]]
    assert data["coordination_draft"] == render_coordination_draft(facts)
    [request] = data["requests"]
    assert [item["entity_id"] for item in request["identifiers"]] == [str(ref["account"]), str(ref["phone"])]
    assert any(getattr(record, "reasons", None) == "cluster_model_error" for record in caplog.records)


@pytest.mark.parametrize(
    "bad",
    [
        "Nhóm có 2 vụ, tổng thiệt hại 99.000.000 đồng, cần xử lý ngay trong hôm nay.",
        "Liên hệ đối tượng qua số 0987111222 để xác minh thêm thông tin cho nhóm này.",
    ],
)
def test_number_guard_rejects_invented_numbers(tmp_path: Path, caplog: pytest.LogCaptureFixture, bad: str) -> None:
    world, ref = cluster_world()
    fake = FakeClient(tool_reply(CLUSTER_TOOL, {"summary": [bad], "request_paragraphs": [REQUEST_BODY]}))
    use_model(world, fake, tmp_path)
    with caplog.at_level(logging.WARNING, logger="app.investigation"):
        response = post_brief(world, ref["a"], version_of(world, ref["a"]))
    data = data_of(response)
    assert fake.calls == 1
    assert data["drafted_by"] == "template"
    assert data["facts"] == CODE_FACTS
    assert "99.000.000" not in response.text and "0987111222" not in response.text
    assert "8.440.000" in data["summary"]
    assert any(getattr(record, "reasons", None) == "cluster_rejected" for record in caplog.records)
    assert all("0987111222" not in record.getMessage() + str(record.__dict__) for record in caplog.records)


def test_model_timeout_falls_back_to_the_template(tmp_path: Path) -> None:
    world, ref = cluster_world()
    fake = FakeClient(tool_reply(CLUSTER_TOOL, GOOD_DRAFT))
    use_model(world, fake, tmp_path, timeout_seconds=0)
    data = data_of(post_brief(world, ref["a"], version_of(world, ref["a"])))
    assert data["drafted_by"] == "template"
    assert data["facts"] == CODE_FACTS


def test_component_changed_during_the_model_call_is_stale(tmp_path: Path) -> None:
    world, ref = cluster_world()

    def change_then_answer(request: Any) -> Any:
        world.casework.set_loss(ref["b"], 1_000_000)
        return tool_reply(CLUSTER_TOOL, GOOD_DRAFT)

    fake = FakeClient(change_then_answer)
    use_model(world, fake, tmp_path)
    response = post_brief(world, ref["a"], version_of(world, ref["a"]))
    assert fake.calls == 1
    assert response.status_code == 409
    assert error_code(response) == "STALE_COMPONENT"
    assert response.json()["data"] is None


def test_stale_version_is_rejected_before_any_model_call(tmp_path: Path) -> None:
    world, ref = cluster_world()
    fake = FakeClient(tool_reply(CLUSTER_TOOL, GOOD_DRAFT))
    use_model(world, fake, tmp_path)
    stale = version_of(world, ref["a"])
    world.casework.set_loss(ref["a"], 99)
    response = post_brief(world, ref["a"], stale)
    assert response.status_code == 409
    assert error_code(response) == "STALE_COMPONENT"
    assert fake.calls == 0


def test_response_holds_only_masked_identifiers(tmp_path: Path) -> None:
    world, ref = cluster_world()
    fake = FakeClient(tool_reply(CLUSTER_TOOL, GOOD_DRAFT))
    use_model(world, fake, tmp_path)
    response = post_brief(world, ref["a"], version_of(world, ref["a"]))
    data = data_of(response)
    identifiers = [item for request in data["requests"] for item in request["identifiers"]]
    assert identifiers
    for item in identifiers:
        assert set(item) == {"entity_id", "entity_type", "masked_value"}
        assert "••••" in item["masked_value"]
    texts = [*data["paragraphs"], *(p for request in data["requests"] for p in request["paragraphs"])]
    assert not any(re.search(r"\d{9,}", text) for text in texts)
    for forbidden in ("full_name", "phone_number", "victim", "incident_summary", "roles", "recipient_case_count"):
        assert forbidden not in response.text
    assert str(ref["bait"]) not in response.text


@pytest.mark.parametrize(("token", "status"), [(RISK_TOKEN, 403), (APPEAL_TOKEN, 403), (CONSOLE_TOKEN, 200)])
def test_brief_scope_is_still_console_read(tmp_path: Path, token: str, status: int) -> None:
    world, ref = cluster_world()
    fake = FakeClient(tool_reply(CLUSTER_TOOL, GOOD_DRAFT))
    use_model(world, fake, tmp_path)
    response = post_brief(world, ref["a"], version_of(world, ref["a"]), token)
    assert response.status_code == status
    assert fake.calls == (1 if status == 200 else 0)
    missing = build_client(world).post(
        f"/api/v1/console/cases/{ref['a']}/component/brief",
        json={"component_version": "sha256:" + "0" * 64},
    )
    assert missing.status_code == 401


def test_library_cluster_maps_confirmed_component_data() -> None:
    now = datetime(2026, 11, 29, 7, 30, tzinfo=UTC)
    account = BriefLink(uid(1), "bank_account", "MB •••• 1234", (uid(11), uid(12)))
    unknown_bank = BriefLink(uid(2), "bank_account", "XYZ •••• 5555", (uid(12),))
    site = BriefLink(uid(3), "url", "lua-dao.example", (uid(11),))
    cluster = library_cluster(
        BriefCluster(
            anchor_case_id=uid(11),
            cases=(
                BriefCase(uid(11), now - timedelta(minutes=20), now - timedelta(minutes=25), 6_440_000, 3),
                BriefCase(uid(12), now - timedelta(minutes=10), None, -5, 0),
            ),
            links=(account, unknown_bank, site),
        )
    )
    assert cluster.cluster_id == "cl-" + uid(11).hex
    assert [case.net_loss_vnd for case in cluster.cases] == [6_440_000, 0]
    assert [(link.kind.value, link.value, link.ref) for link in cluster.links] == [
        ("account", "MB •••• 1234", str(uid(1))),
        ("account", "XYZ •••• 5555", str(uid(2))),
        ("link", "lua-dao.example", str(uid(3))),
    ]
    assert library_bank(account) is not None and library_bank(account).value == "MBB"
    assert library_bank(unknown_bank) is None and library_bank(site) is None
    assert cluster.links[0].case_ids == [uid(11).hex, uid(12).hex]


def test_domain_rules_for_brief_inputs_and_text() -> None:
    when = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)
    count, last = outgoing_transfers(
        [("outgoing", when), ("incoming", when + timedelta(minutes=9)), ("outgoing", when + timedelta(minutes=5))]
    )
    assert (count, last) == (2, when + timedelta(minutes=5))
    assert outgoing_transfers([]) == (0, None)
    edges = [(uid(2), "recipient"), (uid(1), "sender"), (uid(1), "recipient"), (uid(3), "sender")]
    assert link_case_ids("bank_account", edges) == (uid(1), uid(2))
    assert link_case_ids("phone", [(uid(3), "contact"), (uid(3), "sender")]) == (uid(3),)
    facts = BriefFacts(case_count=2, total_confirmed_loss_vnd=8_440_000, common_entity_count=1)
    ai = brief_text(facts, BriefDraft("ai", ("Một.", "Hai."), ("Ba.",), ()))
    assert (ai.summary, ai.paragraphs, ai.coordination_draft, ai.drafted_by) == ("Một.\n\nHai.", ("Một.", "Hai."), "Ba.", "ai")
    no_body = brief_text(facts, BriefDraft("ai", ("Một.",), (), ()))
    assert no_body.coordination_draft == render_coordination_draft(facts)
    template = brief_text(facts, BriefDraft("template", ("Mẫu thư viện.",), ("Ba.",), ()))
    assert template.drafted_by == "template"
    assert template.paragraphs == (render_summary(facts),)
    assert template.coordination_draft == render_coordination_draft(facts)
