import ast
import io
import tokenize
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.features.safety import service
from app.features.safety.api import get_emergency_checklist
from app.features.safety.tests.support import (
    API_PREFIX,
    assert_envelope,
    build_safety_app,
)

SAFETY_ROOT = Path(__file__).parents[1]
SOURCE_FILES = sorted(path for path in SAFETY_ROOT.glob("*.py"))
FORBIDDEN_IMPORT_PREFIXES = (
    "sqlalchemy",
    "asyncpg",
    "boto3",
    "httpx",
    "requests",
    "socket",
    "app.core.db",
    "app.platform",
    "app.agent",
    "app.interfaces",
)
SENSITIVE_ERROR_TEXT = "raw message 0123456789 secret"


def imported_modules(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_feature_uses_flat_layout_with_required_files():
    names = {path.name for path in SOURCE_FILES}

    assert {"router.py", "schemas.py", "service.py", "rules.py", "api.py"} <= names
    assert (SAFETY_ROOT / "tests").is_dir()
    assert not [path for path in SAFETY_ROOT.iterdir() if path.is_dir() and path.name not in {"tests", "__pycache__"}]


@pytest.mark.parametrize("path", SOURCE_FILES, ids=lambda path: path.name)
def test_safety_modules_have_no_db_ai_platform_or_other_feature_imports(path):
    for module in imported_modules(path):
        assert not module.startswith(FORBIDDEN_IMPORT_PREFIXES), f"{path.name} imports {module}"
        if module.startswith("app.features."):
            assert module.startswith("app.features.safety"), f"{path.name} imports {module}"
        if module.startswith("app.core."):
            assert module in {"app.core.responses", "app.core.rate_limit"}, f"{path.name} imports {module}"


@pytest.mark.parametrize("path", [*SOURCE_FILES, *sorted((SAFETY_ROOT / "tests").glob("*.py"))], ids=lambda path: path.name)
def test_safety_files_have_no_comments_or_docstrings(path):
    source = path.read_text(encoding="utf-8")
    comments = [
        token.string
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT
    ]
    assert comments == []
    tree = ast.parse(source)
    scopes = [tree, *(node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))]
    assert not [scope for scope in scopes if ast.get_docstring(scope)]


def test_router_has_no_local_error_handling_or_response_construction():
    tree = ast.parse((SAFETY_ROOT / "router.py").read_text(encoding="utf-8"))
    nodes = list(ast.walk(tree))

    assert not [node for node in nodes if isinstance(node, (ast.Try, ast.Raise))]
    called = {node.func.id for node in nodes if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert "success_response" in called


def test_unexpected_error_in_scam_check_is_handled_by_global_pipeline(monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError(SENSITIVE_ERROR_TEXT)

    monkeypatch.setattr(service, "check_message", fail)
    with TestClient(build_safety_app(), raise_server_exceptions=False) as client:
        response = client.post(f"{API_PREFIX}/scam-checks/message", json={"content": "Xin chào"})

    body = assert_envelope(response)
    assert response.status_code == 500
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert body["error"]["details"] == []
    assert SENSITIVE_ERROR_TEXT not in response.text
    assert "Traceback" not in response.text


def test_unexpected_error_in_checklist_is_handled_by_global_pipeline(monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError(SENSITIVE_ERROR_TEXT)

    monkeypatch.setattr(service, "build_checklist", fail)
    with TestClient(build_safety_app(), raise_server_exceptions=False) as client:
        response = client.get(f"{API_PREFIX}/emergency-checklist")

    body = assert_envelope(response)
    assert response.status_code == 500
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert SENSITIVE_ERROR_TEXT not in response.text


def test_api_facade_checklist_returns_dto_not_internal_objects():
    data = get_emergency_checklist("wrong_transfer")

    dumped = data.model_dump(mode="json")
    assert [item["code"] for item in dumped["items"]][:2] == ["STOP_FURTHER_PAYMENT", "NO_SECOND_TRANSFER"]
