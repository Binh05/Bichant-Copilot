import ast
import re
import sys
from pathlib import Path

from app.features.casework.infrastructure.models.base import CaseworkBase
from app.features.casework.web.router import router

FEATURE_ROOT = Path(__file__).parents[1]
SCHEMA_SQL = Path(__file__).parents[4] / "alembic" / "schema.sql"
FEATURE_PACKAGE = "app.features.casework"
FORBIDDEN_FILE_NAMES = {"service.py", "repo.py", "schemas.py", "models.py", "events.py"}
CONTRACT_ROUTES = {
    ("POST", "/cases"),
    ("GET", "/cases/{case_id}"),
    ("DELETE", "/cases/{case_id}"),
    ("POST", "/cases/{case_id}/evidence/images"),
    ("POST", "/cases/{case_id}/evidence/text"),
    ("GET", "/cases/{case_id}/evidence"),
    ("GET", "/cases/{case_id}/evidence/{evidence_id}/content"),
    ("DELETE", "/cases/{case_id}/evidence/{evidence_id}"),
    ("POST", "/cases/{case_id}/evidence/{evidence_id}/retry"),
    ("POST", "/cases/{case_id}/processing"),
    ("GET", "/cases/{case_id}/review"),
    ("PATCH", "/cases/{case_id}/fields/{field_id}"),
    ("GET", "/cases/{case_id}/follow-up-questions"),
    ("PUT", "/cases/{case_id}/follow-up-questions/{question_id}/answer"),
    ("PUT", "/cases/{case_id}/follow-up-questions/{question_id}/skip"),
    ("PUT", "/cases/{case_id}/reporter"),
    ("POST", "/cases/{case_id}/confirm"),
    ("GET", "/cases/{case_id}/timeline"),
    ("PATCH", "/cases/{case_id}/transactions/{transaction_id}"),
    ("POST", "/cases/{case_id}/transactions"),
    ("GET", "/cases/{case_id}/action-items"),
    ("PATCH", "/cases/{case_id}/action-items/{item_id}"),
    ("PUT", "/cases/{case_id}/narrative"),
    ("POST", "/cases/{case_id}/documents"),
    ("GET", "/cases/{case_id}/documents"),
    ("GET", "/cases/{case_id}/documents/{document_id}/content"),
}


def feature_files(*parts: str) -> list[Path]:
    root = FEATURE_ROOT.joinpath(*parts)
    return [path for path in root.rglob("*.py") if "__pycache__" not in path.parts]


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_required_structure_exists_and_forbidden_aggregates_do_not() -> None:
    for relative in (
        "api.py",
        "contracts.py",
        "web/router.py",
        "web/schemas",
        "application",
        "domain",
        "infrastructure/models",
        "infrastructure/repositories",
        "tests",
    ):
        assert (FEATURE_ROOT / relative).exists(), relative
    names = {path.name for path in FEATURE_ROOT.rglob("*.py")}
    assert not names & FORBIDDEN_FILE_NAMES
    assert len(feature_files("application")) >= 15
    assert len(feature_files("infrastructure", "models")) >= 9


def test_domain_is_pure_python() -> None:
    allowed_roots = set(sys.stdlib_module_names)
    for path in feature_files("domain"):
        for module in imports_of(path):
            root = module.split(".")[0]
            assert root in allowed_roots or module.startswith(f"{FEATURE_PACKAGE}.domain"), f"{path.name}: {module}"


def test_layers_depend_in_one_direction() -> None:
    for path in feature_files("web"):
        for module in imports_of(path):
            assert not module.startswith(f"{FEATURE_PACKAGE}.infrastructure"), f"{path.name}: {module}"
    for path in feature_files("application"):
        for module in imports_of(path):
            assert not module.startswith(f"{FEATURE_PACKAGE}.web"), f"{path.name}: {module}"
            if module.startswith(f"{FEATURE_PACKAGE}.infrastructure"):
                assert path.name == "composition.py", f"{path.name}: {module}"
    for path in feature_files("infrastructure"):
        for module in imports_of(path):
            assert not module.startswith(f"{FEATURE_PACKAGE}.web"), f"{path.name}: {module}"
            if module.startswith(f"{FEATURE_PACKAGE}.application"):
                assert module == f"{FEATURE_PACKAGE}.application.ports", f"{path.name}: {module}"


def test_feature_never_imports_other_features_and_api_is_a_thin_facade() -> None:
    for path in feature_files():
        for module in imports_of(path):
            if module.startswith("app.features."):
                assert module.split(".")[2] == "casework", f"{path.name}: {module}"
            assert not module.startswith("app.interfaces"), f"{path.name}: {module}"
    for module in imports_of(FEATURE_ROOT / "api.py"):
        assert module.startswith(f"{FEATURE_PACKAGE}.application") or module == f"{FEATURE_PACKAGE}.contracts"
    for module in imports_of(FEATURE_ROOT / "contracts.py"):
        assert module.split(".")[0] in set(sys.stdlib_module_names)


def test_runtime_code_has_no_queue_event_or_streaming_constructs() -> None:
    banned = (
        ("bro" "ker"),
        ("web" "socket"),
        ("event" "source"),
        ("background" "tasks"),
        ("streaming" "response"),
        ("pub" "/sub"),
        ("event" "_bus"),
    )
    for path in feature_files():
        if path.parent.name == "tests":
            continue
        source = path.read_text(encoding="utf-8").lower()
        for word in banned:
            assert word not in source, f"{path.name}: {word}"
        assert "pub/sub" not in source and "event_bus" not in source


def test_router_is_http_only() -> None:
    source = (FEATURE_ROOT / "web" / "router.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    forbidden_names = {
        ("JSON" "Response"),
        ("HTTP" "Exception"),
        ("ORJSON" "Response"),
        "Exception",
        "AppException",
    }
    assert not names & forbidden_names
    assert not any(isinstance(node, (ast.Try, ast.Raise)) for node in ast.walk(tree))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef):
            returns = ast.unparse(node.returns) if node.returns else ""
            assert returns.startswith("ApiResponse["), node.name
            assert "success_response" in ast.unparse(node), node.name


def test_routes_match_the_documented_contract_exactly() -> None:
    routes = {(method, route.path) for route in router.routes for method in route.methods}
    assert routes == CONTRACT_ROUTES
    assert not any(path in {"/emergency-checklist", "/scam-checks/message"} for _, path in routes)


def test_models_mirror_the_schema_sql_columns() -> None:
    sql = SCHEMA_SQL.read_text(encoding="utf-8")
    declared: dict[str, set[str]] = {}
    for match in re.finditer(r"CREATE TABLE (\w+) \((.*?)\n\);", sql, re.DOTALL):
        columns = {
            found.group(1)
            for line in match.group(2).splitlines()
            if (found := re.match(r"\s*([a-z_0-9]+)\s+(?:UUID|TEXT|BYTEA|JSONB|SMALLINT|INTEGER|BIGINT|BOOLEAN|TIMESTAMPTZ|NUMERIC)\b", line))
        }
        declared[match.group(1)] = columns
    tables = CaseworkBase.metadata.tables
    assert set(tables) == {
        "cases",
        "evidence",
        "extracted_fields",
        "transactions",
        "followup_questions",
        "action_items",
        "generated_documents",
        "entities",
        "case_entities",
    }
    for name, table in tables.items():
        assert {column.name for column in table.columns} == declared[name], name
    assert not {"risk_flags", "appeals", "idempotency_keys"} & set(tables)
