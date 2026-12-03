import ast
import asyncio
import io
import logging
import re
import tokenize
from pathlib import Path
from typing import Any

import pytest
from acceptance_support import (
    ACCOUNT_NUMBER,
    MCP_KEY,
    REASON_CODES,
    Platform,
    data_of,
)
from foundation_support import (
    FINGERPRINT_SECRET,
    PARTNER_KEY,
    SIGNING_SECRET,
    STAFF_TOKEN,
)
from mcp.server.mcpserver.exceptions import ToolError
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from app import worker
from app.interfaces.mcp.server import MESSAGE_TOOL, RECIPIENT_TOOL, build_server
from app.platform.llm.client import VisionReader

PROJECT_ROOT = Path(__file__).parents[1]
APP_ROOT = PROJECT_ROOT / "app"
API = "/api/v1"
FEATURES = {"casework", "safety", "investigation", "risk_registry"}
FORBIDDEN_RUNTIME_WORDS = re.compile(
    r"\b(kafka|aiokafka|celery|dramatiq|rabbitmq|aio_pika|pika|redis|outbox|pubsub|event_bus|eventbus|domain_event|"
    r"agent_events|sse_starlette|EventSourceResponse|StreamingResponse|WebSocket|websockets|BackgroundTasks|background_tasks)\b",
    re.IGNORECASE,
)
FORBIDDEN_QUEUE_CALLS = re.compile(r"asyncio\.Queue|multiprocessing\.Queue|queue\.Queue|import queue\b|text/event-stream")
PERMITTED_DIRECTIVES = re.compile(r"#\s*(noqa(:\s*[A-Z0-9, ]+)?|type:\s*ignore(\[[a-z-, ]+\])?)\s*$")
APP_AND_ACCEPTANCE_FILES = [
    *(path for path in APP_ROOT.rglob("*.py") if "__pycache__" not in path.parts),
    *PROJECT_ROOT.glob("tests/test_acceptance_*.py"),
    PROJECT_ROOT / "tests" / "acceptance_support.py",
]


def runtime_sources() -> list[Path]:
    return [path for path in APP_ROOT.rglob("*.py") if "__pycache__" not in path.parts and "tests" not in path.parts]


def call_tool(name: str, arguments: dict[str, Any]) -> Any:
    return asyncio.run(build_server().call_tool(name, arguments))


def test_only_the_four_business_features_exist() -> None:
    present = {path.name for path in (APP_ROOT / "features").iterdir() if path.is_dir() and path.name != "__pycache__"}
    assert present == FEATURES


def test_ddd_lite_features_have_no_aggregate_files_and_safety_stays_flat() -> None:
    for feature in ("casework", "investigation", "risk_registry"):
        root = APP_ROOT / "features" / feature
        names = {path.name for path in root.rglob("*.py") if "tests" not in path.parts}
        assert not names & {"service.py", "repo.py", "schemas.py", "models.py", "repository.py"}, feature
        assert (root / "api.py").exists()
        assert (root / "web" / "router.py").exists()
        assert (root / "application").is_dir() and (root / "domain").is_dir() and (root / "infrastructure").is_dir()
    safety = APP_ROOT / "features" / "safety"
    assert {path.name for path in safety.glob("*.py")} >= {"router.py", "schemas.py", "service.py", "rules.py", "api.py"}
    assert not [path for path in safety.rglob("*") if path.is_dir() and path.name in {"application", "domain", "infrastructure", "web"}]


def test_runtime_code_contains_no_kafka_event_queue_sse_or_websocket_constructs() -> None:
    assert not (APP_ROOT / "core" / "events.py").exists()
    offenders: list[str] = []
    for path in runtime_sources():
        text = path.read_text(encoding="utf-8")
        if FORBIDDEN_RUNTIME_WORDS.search(text) or FORBIDDEN_QUEUE_CALLS.search(text):
            offenders.append(str(path.relative_to(PROJECT_ROOT)))
    assert offenders == []
    for path in APP_ROOT.rglob("*.py"):
        assert "event" not in path.stem.lower() or "tests" in path.parts, path


def test_declared_dependencies_and_schema_have_no_broker_event_or_agent_framework() -> None:
    pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8").lower()
    requirements = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8", errors="ignore").lower()
    schema = (PROJECT_ROOT / "alembic" / "schema.sql").read_text(encoding="utf-8").lower()
    for term in ("kafka", "celery", "dramatiq", "redis", "rabbit", "pika", "langchain", "langgraph", "crewai", "autogen", "faststream"):
        assert term not in pyproject, term
        assert term not in requirements, term
    assert "agent_events" not in schema
    assert "outbox" not in schema
    migrations = "".join(path.read_text(encoding="utf-8").lower() for path in (PROJECT_ROOT / "alembic").rglob("*.sql"))
    assert "agent_events" not in migrations
    assert "outbox" not in migrations


def test_mounted_application_has_no_websocket_streaming_or_event_routes(stack: Platform) -> None:
    assert not [route for route in stack.app.routes if isinstance(route, WebSocketRoute)]
    paths = {route.path for route in stack.app.routes if hasattr(route, "path")}
    assert not [path for path in paths if re.search(r"event|stream|/ws|sse|progress|poll|job", path)]
    with pytest.raises(WebSocketDisconnect), stack.client.websocket_connect(f"{API}/cases/x/ws"):
        pass
    victim = stack.create_case()
    victim.upload(b"\x89PNG\r\n\x1a\n")
    response = victim.call("GET", "")
    assert "text/event-stream" not in response.headers["content-type"]


def test_background_work_is_a_plain_periodic_worker_calling_services_directly() -> None:
    names = [job.name for job in worker.build_jobs()]
    assert names == ["expired_case_cleanup", "risk_flag_reconcile", "idempotency_purge"]
    source = (APP_ROOT / "worker.py").read_text(encoding="utf-8")
    assert "from app.features.casework.api import delete_expired_cases" in source
    assert not re.search(r"import (queue|sched|threading)|ThreadPool|ProcessPool", source)


def test_cross_feature_imports_go_through_api_and_shared_layers_never_import_features() -> None:
    violations: list[str] = []
    for path in runtime_sources():
        relative = path.relative_to(APP_ROOT).parts
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                modules.append(node.module)
            elif isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            for module in modules:
                parts = module.split(".")
                if parts[:2] != ["app", "features"] or len(parts) < 3:
                    continue
                target = parts[2]
                if relative[0] in {"core", "platform", "agent"} or relative[0] == "features" and relative[1] != target and not module.endswith(".api") or relative[0] == "interfaces" and not module.endswith(".api"):
                    violations.append(f"{path.relative_to(PROJECT_ROOT)} -> {module}")
    assert violations == []


def test_feature_dependency_graph_has_no_cycles() -> None:
    edges: dict[str, set[str]] = {name: set() for name in FEATURES}
    for path in runtime_sources():
        relative = path.relative_to(APP_ROOT).parts
        if relative[0] != "features":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app.features."):
                target = node.module.split(".")[2]
                if target != relative[1]:
                    edges[relative[1]].add(target)

    def reachable(start: str) -> set[str]:
        seen: set[str] = set()
        stack_: list[str] = [start]
        while stack_:
            for nxt in edges[stack_.pop()]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack_.append(nxt)
        return seen

    for feature in FEATURES:
        assert feature not in reachable(feature), (feature, edges)
    assert "investigation" not in edges["casework"] | edges["risk_registry"] | edges["safety"]


def test_api_facades_expose_only_dtos_and_functions_never_orm_models() -> None:
    import importlib
    import inspect

    for feature in ("casework", "investigation", "risk_registry", "safety"):
        module = importlib.import_module(f"app.features.{feature}.api")
        for name in getattr(module, "__all__", []):
            exported = getattr(module, name)
            module_name = getattr(exported, "__module__", "")
            assert ".infrastructure" not in module_name, (feature, name)
            assert ".models" not in module_name, (feature, name)
            if inspect.isclass(exported):
                assert not hasattr(exported, "__table__"), (feature, name)


def test_runtime_agent_package_is_empty_and_nothing_imports_it() -> None:
    for path in (APP_ROOT / "agent").glob("*.py"):
        assert ast.parse(path.read_text(encoding="utf-8")).body == [], path
    for path in runtime_sources():
        if "agent" in path.relative_to(APP_ROOT).parts[:1]:
            continue
        assert "app.agent" not in path.read_text(encoding="utf-8"), path


def test_vision_boundary_is_a_single_read_method_with_no_tools() -> None:
    from app.features.casework.application.ports import VisionPort
    from app.platform.llm.giovang import GioVangVisionProvider

    public = {name for name in vars(VisionPort) if not name.startswith("_")}
    assert public == {"read_case"}
    assert {name for name in dir(VisionReader) if not name.startswith("_")} == {"read_case"}
    assert {name for name in dir(GioVangVisionProvider) if not name.startswith("_")} == {"extract_case"}
    source = (APP_ROOT / "platform" / "llm" / "client.py").read_text(encoding="utf-8")
    assert not re.search(r"\btools?\b|function_call|tool_choice|storage|session|get_session_maker", source)
    adapter = (APP_ROOT / "platform" / "llm" / "giovang.py").read_text(encoding="utf-8")
    assert not re.search(r"storage|session|get_session_maker|sqlalchemy|app\.features", adapter)


def test_sources_and_acceptance_tests_have_no_comments_or_docstrings() -> None:
    offenders: list[str] = []
    for path in APP_AND_ACCEPTANCE_FILES:
        text = path.read_text(encoding="utf-8")
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT and not PERMITTED_DIRECTIVES.fullmatch(token.string.strip()):
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{token.start[0]} comment")
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node):
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{getattr(node, 'lineno', 1)} docstring")
    assert offenders == []


def test_money_is_integer_vnd_in_every_contract_model() -> None:
    offenders: list[str] = []
    for path in runtime_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and re.search(r"(vnd|amount|loss)", node.target.id)
                and re.search(r"float|Decimal", ast.unparse(node.annotation))
            ):
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{node.lineno}:{node.target.id}")
    assert offenders == []


def test_mcp_exposes_exactly_two_read_only_check_tools_with_minimal_inputs(stack: Platform) -> None:
    tools = asyncio.run(build_server().list_tools())
    by_name = {tool.name: tool for tool in tools}
    assert set(by_name) == {RECIPIENT_TOOL, MESSAGE_TOOL}
    assert set(by_name[RECIPIENT_TOOL].input_schema["properties"]) == {"account_number", "bank_code"}
    assert set(by_name[MESSAGE_TOOL].input_schema["properties"]) == {"content"}
    for forbidden in (
        "approve_risk_flag",
        "create_risk_flag",
        "revoke_risk_flag",
        "resolve_appeal",
        "delete_case",
        "get_case",
        "transfer_money",
        "submit_report",
    ):
        with pytest.raises(ToolError):
            call_tool(forbidden, {})


def test_mcp_account_check_follows_the_real_registry_and_changes_nothing(stack: Platform) -> None:
    first, second, flag = stack.two_reporter_flag()
    snapshot = (dict(stack.registry_store.state.flags), dict(stack.casework.store.state.cases))
    arguments = {"account_number": ACCOUNT_NUMBER, "bank_code": "VCB"}
    before = call_tool(RECIPIENT_TOOL, arguments).structured_content
    assert before["decision"] == "no_match"
    assert before["match"] is False
    stack.approve_flag(flag)
    approved_snapshot = (dict(stack.registry_store.state.flags), dict(stack.casework.store.state.cases))
    result = call_tool(RECIPIENT_TOOL, arguments)
    warned = result.structured_content
    assert warned["decision"] == "warn"
    assert warned["match"] is True
    assert set(warned) == {"match", "risk_level", "decision", "reason_codes", "message", "checked_at", "disclaimer"}
    assert set(warned["reason_codes"]) <= set(REASON_CODES) | {"APPROVED_RISK_FLAG", "RECENT_REPORTS", "REPEATED_TRANSFER_PATTERN"}
    rendered = str(result)
    for hidden in (first.case_id, second.case_id, flag["flag_id"], flag["entity_id"], ACCOUNT_NUMBER, "appeal", "staff-demo"):
        assert hidden not in rendered
    assert (dict(stack.registry_store.state.flags), dict(stack.casework.store.state.cases)) == approved_snapshot
    assert snapshot[1] == approved_snapshot[1]
    stack.decide_flag(data_of(stack.staff("GET", "/console/risk-flags"))["items"][0], "revoke")
    assert call_tool(RECIPIENT_TOOL, arguments).structured_content["decision"] == "no_match"


def test_mcp_message_tool_matches_the_http_scam_check(stack: Platform) -> None:
    content = "Nộp 12 triệu để rút tiền"
    http = data_of(stack.client.post(f"{API}/scam-checks/message", json={"content": content}))
    mcp = call_tool(MESSAGE_TOOL, {"content": content}).structured_content
    assert mcp == http
    assert {"advice", "categories", "guidance", "sources", "checked_by"} <= set(mcp)
    assert mcp["checked_by"] == "rules"
    assert call_tool(MESSAGE_TOOL, {"content": "Chiều nay đi ăn cơm"}).structured_content["matched_patterns"] == []


def test_mcp_runs_only_over_stdio_and_is_not_mounted_in_the_http_app() -> None:
    server_source = (APP_ROOT / "interfaces" / "mcp" / "server.py").read_text(encoding="utf-8")
    assert 'run("stdio")' in server_source
    assert not re.search(r"sse|streamable|http", server_source.replace("httpx", ""), re.IGNORECASE)
    main_source = (APP_ROOT / "main.py").read_text(encoding="utf-8")
    assert "mcp" not in main_source.lower()
    assert MCP_KEY not in server_source


def test_entire_closed_loop_logs_no_credentials_pii_urls_or_storage_keys(
    stack: Platform,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    first = stack.ready_case()
    second = stack.ready_case()
    flag = stack.create_flag(first)
    stack.approve_flag(flag)
    check = stack.check_account()
    reference = data_of(check)["appeal_reference"]
    stack.client.post(
        f"{API}/appeals",
        json={"appeal_reference": reference, "contact_email": "owner@example.com", "statement": "Tôi là chủ tài khoản đây."},
        headers={"Idempotency-Key": "closed-loop-appeal"},
    )
    first.call("POST", "/documents", key="closed-loop-docs", json={"document_types": ["statement"]})
    call_tool(RECIPIENT_TOOL, {"account_number": ACCOUNT_NUMBER, "bank_code": "VCB"})
    stack.staff("GET", "/console/appeals")
    stack.client.get(f"{API}/console/cases", headers={"Authorization": "Bearer wrong-secret-value"})
    stack.client.post(f"{API}/risk-checks/accounts", json={"account_number": "1"}, headers={"X-API-Key": "wrong-key-value"})
    first.delete()
    second.delete()
    keys = list(stack.storage_objects())
    forbidden = [
        first.token,
        second.token,
        STAFF_TOKEN,
        PARTNER_KEY,
        MCP_KEY,
        SIGNING_SECRET,
        FINGERPRINT_SECRET,
        "wrong-secret-value",
        "wrong-key-value",
        ACCOUNT_NUMBER,
        "0912345678",
        "owner@example.com",
        "Tôi là chủ tài khoản đây.",
        reference,
        "https://files.test",
        "Nguyen Thi Lan",
        *keys,
    ]
    for record in caplog.records:
        rendered = record.getMessage() + repr(vars(record))
        for value in forbidden:
            assert value not in rendered, (record.name, record.levelname, value[:12])
