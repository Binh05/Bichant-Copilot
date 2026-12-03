import ast
import asyncio
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from foundation_support import PARTNER_KEY, STAFF_TOKEN, build_settings
from giovang_agent.llm import FakeClient, tool_reply
from integration_support import install_settings
from mcp.server.mcpserver.exceptions import ToolError

from app.core.config import Settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import Principal
from app.features.risk_registry.api import AccountRiskCheckDto
from app.interfaces.mcp import checks
from app.interfaces.mcp.server import MESSAGE_TOOL, RECIPIENT_TOOL, build_server

MCP_KEY = "mcp-client-key-" + "m" * 32
OTHER_MCP_KEY = "mcp-other-key-" + "o" * 32
PROJECT_ROOT = Path(__file__).parents[1]
MCP_ROOT = PROJECT_ROOT / "app" / "interfaces" / "mcp"
ACCOUNT_NUMBER = "970412345678"
MCP_CREDENTIALS = [{"key_id": "mcp-demo", "secret": MCP_KEY, "scopes": ["mcp:check"]}]
MCP_LIFECYCLE_IMPORTS = {"server.py": {"app.platform.llm.runner"}}
MESSAGE_RESULT_KEYS = {
    "risk_level",
    "matched_patterns",
    "reasons",
    "recommended_actions",
    "wrong_transfer_guidance",
    "disclaimer",
    "advice",
    "categories",
    "guidance",
    "sources",
    "checked_by",
}


def warning_dto() -> AccountRiskCheckDto:
    return AccountRiskCheckDto(
        match=True,
        risk_level="high",
        decision="warn",
        reason_codes=("MULTIPLE_REPORTS",),
        message="Tài khoản này có cảnh báo rủi ro đã được duyệt.",
        appeal_reference="gv_appeal_ref_secret",
        checked_at=datetime(2026, 11, 29, 7, 31, tzinfo=UTC),
        disclaimer="Cảnh báo dựa trên báo cáo hiện có.",
    )


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield from install_settings(
        monkeypatch,
        build_settings(mcp_credentials=MCP_CREDENTIALS, mcp_client_key=MCP_KEY),
    )


@pytest.fixture
def delegated(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    async def fake_check(account_number: str, bank_code: str) -> AccountRiskCheckDto:
        calls.append((account_number, bank_code))
        return warning_dto()

    monkeypatch.setattr(checks, "check_recipient_account", fake_check)
    return calls


def call(name: str, arguments: dict[str, str]):
    return asyncio.run(build_server().call_tool(name, arguments))


def expect_tool_error(name: str, arguments: dict[str, str]) -> str:
    with pytest.raises(ToolError) as captured:
        call(name, arguments)
    return str(captured.value)


def test_server_exposes_exactly_the_two_check_tools(settings: Settings) -> None:
    tools = asyncio.run(build_server().list_tools())
    assert sorted(tool.name for tool in tools) == sorted([RECIPIENT_TOOL, MESSAGE_TOOL])
    assert {tool.name: tool.description for tool in tools}[RECIPIENT_TOOL]


def test_recipient_tool_delegates_to_risk_registry_and_omits_appeal_reference(
    delegated: list[tuple[str, str]],
) -> None:
    result = call(RECIPIENT_TOOL, {"account_number": ACCOUNT_NUMBER, "bank_code": "VCB"})
    assert delegated == [(ACCOUNT_NUMBER, "VCB")]
    assert result.is_error is not True
    assert result.structured_content == {
        "match": True,
        "risk_level": "high",
        "decision": "warn",
        "reason_codes": ["MULTIPLE_REPORTS"],
        "message": "Tài khoản này có cảnh báo rủi ro đã được duyệt.",
        "checked_at": "2026-11-29T07:31:00+00:00",
        "disclaimer": "Cảnh báo dựa trên báo cáo hiện có.",
    }
    assert "appeal" not in str(result)
    assert ACCOUNT_NUMBER not in str(result)


def test_message_tool_delegates_to_safety_check(settings: Settings) -> None:
    result = call(MESSAGE_TOOL, {"content": "Nộp phí để rút tiền"})
    content = result.structured_content
    assert content["risk_level"] == "high"
    assert "WITHDRAWAL_FEE" in content["matched_patterns"]
    assert set(content) == MESSAGE_RESULT_KEYS
    assert content["checked_by"] == "rules"
    assert content["categories"] == ["withdrawal_fee"]
    assert content["advice"]
    assert content["sources"]
    assert all(source["url"].startswith("https://") for source in content["sources"])


def test_message_tool_returns_the_model_verdict_fields(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    advice = "Bạn đừng chuyển tiền sang tài khoản khác. Hãy tự liên hệ ngân hàng để tra soát."
    fake = FakeClient(
        tool_reply(
            "submit_verdict",
            {
                "risk": "high",
                "categories": ["refund_other_account"],
                "about_mistaken_transfer": True,
                "mistaken_transfer_side": "recipient",
                "advice": advice,
                "advice_ids": ["K-21"],
            },
        )
    )
    monkeypatch.setattr("app.features.safety.service.checker_client", lambda: fake)
    content = call(MESSAGE_TOOL, {"content": "Em chuyển nhầm 2 triệu, chị hoàn lại giúp em vào tài khoản này nhé"}).structured_content
    assert fake.calls == 1
    assert content["checked_by"] == "ai"
    assert content["risk_level"] == "high"
    assert content["advice"] and content["advice"] != advice
    assert content["categories"] == ["refund_other_account"]
    assert len(content["guidance"]) == 4
    assert "Công an TP Hà Nội" in {source["label"] for source in content["sources"]}


def test_slow_message_check_times_out_with_service_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for _ in install_settings(
        monkeypatch,
        build_settings(
            mcp_credentials=MCP_CREDENTIALS,
            mcp_client_key=MCP_KEY,
            mcp_message_check_timeout_seconds=0.05,
        ),
    ):

        async def slow(request: object) -> None:
            await asyncio.sleep(5)

        monkeypatch.setattr(checks, "check_scam_message", slow)
        message = expect_tool_error(MESSAGE_TOOL, {"content": "Nộp phí để rút tiền"})
        assert "SERVICE_UNAVAILABLE" in message
        assert "rút tiền" not in message


def test_message_tool_rejects_blank_content_without_echo(settings: Settings) -> None:
    message = expect_tool_error(MESSAGE_TOOL, {"content": "   "})
    assert "VALIDATION_ERROR" in message


def test_recipient_tool_rejects_oversized_input_before_delegating(delegated: list[tuple[str, str]]) -> None:
    message = expect_tool_error(RECIPIENT_TOOL, {"account_number": "9" * 65, "bank_code": "VCB"})
    assert "VALIDATION_ERROR" in message
    assert "9999" not in message
    assert delegated == []


def test_upstream_application_error_becomes_safe_tool_error(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    async def failing(account_number: str, bank_code: str) -> AccountRiskCheckDto:
        raise AppException(ErrorCode.DATABASE_UNAVAILABLE)

    monkeypatch.setattr(checks, "check_recipient_account", failing)
    message = expect_tool_error(RECIPIENT_TOOL, {"account_number": ACCOUNT_NUMBER, "bank_code": "VCB"})
    assert "DATABASE_UNAVAILABLE" in message
    assert ACCOUNT_NUMBER not in message


def test_unexpected_upstream_error_does_not_leak_detail(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    async def failing(account_number: str, bank_code: str) -> AccountRiskCheckDto:
        raise RuntimeError("postgres password leaked")

    monkeypatch.setattr(checks, "check_recipient_account", failing)
    message = expect_tool_error(RECIPIENT_TOOL, {"account_number": ACCOUNT_NUMBER, "bank_code": "VCB"})
    assert "postgres password leaked" not in message
    assert ACCOUNT_NUMBER not in message


def test_slow_upstream_call_times_out_with_service_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for _ in install_settings(
        monkeypatch,
        build_settings(mcp_credentials=MCP_CREDENTIALS, mcp_client_key=MCP_KEY, mcp_tool_timeout_seconds=0.05),
    ):

        async def slow(account_number: str, bank_code: str) -> AccountRiskCheckDto:
            await asyncio.sleep(5)
            return warning_dto()

        monkeypatch.setattr(checks, "check_recipient_account", slow)
        message = expect_tool_error(RECIPIENT_TOOL, {"account_number": ACCOUNT_NUMBER, "bank_code": "VCB"})
        assert "SERVICE_UNAVAILABLE" in message


def test_rate_limit_applies_per_mcp_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for _ in install_settings(
        monkeypatch,
        build_settings(
            mcp_credentials=MCP_CREDENTIALS,
            mcp_client_key=MCP_KEY,
            partner_rate_limit_per_minute=1,
            partner_rate_limit_burst=1,
        ),
    ):
        server = build_server()
        asyncio.run(server.call_tool(MESSAGE_TOOL, {"content": "Nộp phí để rút tiền"}))
        with pytest.raises(ToolError) as captured:
            asyncio.run(server.call_tool(MESSAGE_TOOL, {"content": "Nộp phí để rút tiền"}))
        assert "RATE_LIMITED" in str(captured.value)


def test_missing_client_key_is_rejected_before_delegation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for _ in install_settings(monkeypatch, build_settings(mcp_credentials=MCP_CREDENTIALS, mcp_client_key=None)):

        async def forbidden(account_number: str, bank_code: str) -> AccountRiskCheckDto:
            raise AssertionError("delegate must not run")

        monkeypatch.setattr(checks, "check_recipient_account", forbidden)
        message = expect_tool_error(RECIPIENT_TOOL, {"account_number": ACCOUNT_NUMBER, "bank_code": "VCB"})
        assert "AUTHENTICATION_REQUIRED" in message


@pytest.mark.parametrize("presented", [OTHER_MCP_KEY, PARTNER_KEY, STAFF_TOKEN])
def test_unknown_staff_and_partner_keys_are_not_mcp_credentials(
    monkeypatch: pytest.MonkeyPatch,
    presented: str,
) -> None:
    for _ in install_settings(
        monkeypatch,
        build_settings(mcp_credentials=MCP_CREDENTIALS, mcp_client_key=presented),
    ):
        assert "INVALID_CREDENTIAL" in expect_tool_error(MESSAGE_TOOL, {"content": "Nộp phí để rút tiền"})


def test_mcp_credential_cannot_authenticate_as_partner_or_staff(settings: Settings) -> None:
    from app.core.security import get_credential_registry

    registry = get_credential_registry()
    assert registry.authenticate_partner(MCP_KEY) is None
    assert registry.authenticate_staff(MCP_KEY) is None
    assert registry.authenticate_mcp(PARTNER_KEY) is None


def test_principal_without_check_scope_is_forbidden(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
) -> None:
    class Registry:
        def authenticate_mcp(self, presented: str) -> Principal:
            return Principal(key_id="mcp-demo", kind="mcp", scopes=frozenset({"risk:review"}))

    monkeypatch.setattr(checks, "get_credential_registry", lambda: Registry())
    with pytest.raises(AppException) as captured:
        checks.authorize_client()
    assert captured.value.code == ErrorCode.INSUFFICIENT_SCOPE


def test_settings_reject_mcp_secret_shared_with_partner() -> None:
    with pytest.raises(ValueError):
        build_settings(
            mcp_credentials=[{"key_id": "mcp-demo", "secret": PARTNER_KEY, "scopes": ["mcp:check"]}],
        )


def test_adapter_imports_only_public_feature_apis_and_no_storage_or_database_layers() -> None:
    forbidden_roots = {"sqlalchemy", "asyncpg", "boto3", "fastapi"}
    for path in MCP_ROOT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                modules.append(node.module)
            for module in modules:
                assert module.split(".")[0] not in forbidden_roots, f"{path} imports {module}"
                if module.startswith("app.platform"):
                    assert module in MCP_LIFECYCLE_IMPORTS.get(path.name, set()), f"{path} imports {module}"
                if module.startswith("app.features"):
                    assert module.endswith(".api"), f"{path} imports {module}"


def test_adapter_exposes_no_flag_mutation_or_case_access() -> None:
    forbidden = (
        "create_risk_flag",
        "approve_risk_flag",
        "reject_risk_flag",
        "revoke_risk_flag",
        "casework",
        "investigation",
    )
    for path in MCP_ROOT.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        for name in forbidden:
            assert name not in source, f"{path} references {name}"


def test_stdio_server_serves_message_check_over_real_transport(tmp_path: Path) -> None:
    script = (
        "import asyncio, sys\n"
        "from mcp import Client, StdioServerParameters\n"
        "async def main():\n"
        "    parameters = StdioServerParameters(\n"
        "        command=sys.executable,\n"
        "        args=['-m', 'app.interfaces.mcp'],\n"
        "        env=dict(__import__('os').environ),\n"
        "    )\n"
        "    async with Client(parameters) as client:\n"
        "        listed = await client.list_tools()\n"
        "        print(sorted(tool.name for tool in listed.tools))\n"
        "        result = await client.call_tool('check_message_scam', {'content': 'Nop phi de rut tien'})\n"
        "        print(result.is_error, result.structured_content['risk_level'])\n"
        "asyncio.run(main())\n"
    )
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DATABASE_", "S3_", "STAFF_", "PARTNER_", "MCP_"))
    }
    environment.update(
        {
            "PYTHONPATH": str(PROJECT_ROOT),
            "MCP_CLIENT_KEY": MCP_KEY,
            "MCP_CREDENTIALS": json.dumps([{"key_id": "mcp-demo", "secret": MCP_KEY, "scopes": ["mcp:check"]}]),
            "PYTHONIOENCODING": "utf-8",
        }
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=environment,
        capture_output=True,        check=False,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr[-800:]
    lines = result.stdout.strip().splitlines()
    assert lines[0] == "['check_message_scam', 'check_recipient_account']"
    assert lines[1].split()[0] in {"False", "None"}
