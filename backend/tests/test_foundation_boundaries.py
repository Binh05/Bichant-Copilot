import ast
import subprocess
import sys
from pathlib import Path

APP_ROOT = Path(__file__).parents[1] / "app"
SHARED_LAYERS = ("core", "platform", "agent")
FORBIDDEN_MODULE_ROOTS = {
    "kafka",
    "aiokafka",
    "confluent_kafka",
    "pika",
    "aio_pika",
    "celery",
    "dramatiq",
    "rq",
    "redis",
    "sse_starlette",
    "websockets",
}
FORBIDDEN_NAMES = {"WebSocket", "EventSourceResponse", "StreamingResponse", "BackgroundTasks"}
MCP_NETWORK_TRANSPORT_PARTS = {
    "sse",
    "streamable_http",
    "streamable_http_manager",
    "_streamable_http_modern",
    "transport_security",
    "websocket",
}
MCP_NETWORK_TRANSPORT_CALLS = {
    "sse_app",
    "streamable_http_app",
    "run_sse_async",
    "run_streamable_http_async",
}
MCP_NETWORK_TRANSPORT_NAMES = {"sse", "streamable-http", "streamable_http", "websocket"}


def module_files(*layers: str) -> list[Path]:
    return [
        path
        for layer in layers
        for path in (APP_ROOT / layer).rglob("*.py")
        if "__pycache__" not in path.parts
    ]


def imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    return modules


def test_shared_layers_never_import_features_or_interfaces() -> None:
    for path in module_files(*SHARED_LAYERS):
        for module in imported_modules(path):
            assert not module.startswith("app.features"), f"{path} imports {module}"
            assert not module.startswith("app.interfaces"), f"{path} imports {module}"


def test_core_depends_only_on_core_and_platform_depends_only_on_core_and_platform() -> None:
    for path in module_files("core"):
        for module in imported_modules(path):
            assert not module.startswith("app.platform"), f"{path} imports {module}"
            assert not module.startswith("app.agent"), f"{path} imports {module}"
    for path in module_files("platform"):
        for module in imported_modules(path):
            assert not module.startswith("app.agent"), f"{path} imports {module}"


def test_runtime_has_no_broker_queue_sse_or_websocket_dependencies() -> None:
    for path in [*module_files(*SHARED_LAYERS), APP_ROOT / "worker.py", APP_ROOT / "main.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for module in imported_modules(path):
            assert module.split(".")[0] not in FORBIDDEN_MODULE_ROOTS, f"{path} imports {module}"
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        assert not names & FORBIDDEN_NAMES, f"{path} uses {names & FORBIDDEN_NAMES}"


def test_runtime_agent_package_has_no_executable_code() -> None:
    for path in module_files("agent"):
        assert path.read_text(encoding="utf-8").strip() == "", f"{path} must stay empty"


def test_application_and_worker_import_without_external_services() -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import app.main, app.worker, app.platform.storage.delivery"],
        cwd=APP_ROOT.parent,
        capture_output=True,        check=False,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr[-500:]


def all_source_files() -> list[Path]:
    return [path for path in APP_ROOT.rglob("*.py") if "__pycache__" not in path.parts and "tests" not in path.parts]


def test_source_never_imports_mcp_network_transports() -> None:
    for path in all_source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                modules = [f"{node.module}.{alias.name}" for alias in node.names] + [node.module]
            for module in modules:
                parts = module.split(".")
                if parts[0] != "mcp":
                    continue
                assert not set(parts[1:]) & MCP_NETWORK_TRANSPORT_PARTS, f"{path} imports {module}"


def test_source_never_starts_mcp_over_network_transports() -> None:
    for path in all_source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                assert node.attr not in MCP_NETWORK_TRANSPORT_CALLS, f"{path} uses {node.attr}"
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "interfaces" in path.parts:
                assert node.value not in MCP_NETWORK_TRANSPORT_NAMES, f"{path} names transport {node.value}"


def test_only_the_mcp_adapter_imports_the_mcp_sdk() -> None:
    for path in all_source_files():
        if "interfaces" in path.parts:
            continue
        for module in imported_modules(path):
            assert module.split(".")[0] != "mcp", f"{path} imports {module}"


def test_mcp_adapter_runs_only_the_stdio_transport() -> None:
    server = (APP_ROOT / "interfaces" / "mcp" / "server.py").read_text(encoding="utf-8")
    run_calls = [
        node
        for node in ast.walk(ast.parse(server))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run"
    ]
    assert run_calls
    for call in run_calls:
        assert [arg.value for arg in call.args if isinstance(arg, ast.Constant)] == ["stdio"]
        assert not call.keywords
