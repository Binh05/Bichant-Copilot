import ast
import dataclasses
import sys
import typing
from pathlib import Path

from app.features.risk_registry import api, contracts
from app.features.risk_registry.web.router import router

FEATURE_ROOT = Path(__file__).parents[1]
FEATURE_PACKAGE = "app.features.risk_registry"
FORBIDDEN_FILE_NAMES = {"service.py", "repo.py", "schemas.py", "models.py", "events.py"}
CONTRACT_ROUTES = {("POST", "/risk-checks/accounts"), ("POST", "/appeals")}
FORBIDDEN_PUBLIC_FIELDS = {
    "fingerprint",
    "account_number",
    "access_token",
    "session",
    "storage_key",
    "victim_profile",
}
ALLOWED_CASEWORK_IMPORTS = {
    "ConfirmedEntitySupportDto",
    "find_confirmed_bank_account",
    "get_confirmed_entity_support",
    "reconcile_entity_support",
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
    assert not {path.name for path in FEATURE_ROOT.rglob("*.py")} & FORBIDDEN_FILE_NAMES
    assert len(feature_files("application")) >= 15
    assert len(feature_files("infrastructure", "models")) >= 3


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


def test_only_casework_public_api_is_imported_from_other_features() -> None:
    importers: set[str] = set()
    for path in feature_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(alias.name.startswith("app.features.") for alias in node.names), path.name
            if not isinstance(node, ast.ImportFrom) or not node.module or not node.module.startswith("app.features."):
                continue
            owner = node.module.split(".")[2]
            if owner == "risk_registry":
                continue
            assert node.module == "app.features.casework.api", f"{path.name}: {node.module}"
            assert {alias.name for alias in node.names} <= ALLOWED_CASEWORK_IMPORTS, path.name
            importers.add(path.name)
        assert not any(module.startswith("app.interfaces") for module in imports_of(path)), path.name
    assert importers == {"casework_gateway.py"}


def test_api_is_a_thin_facade_over_dtos() -> None:
    for module in imports_of(FEATURE_ROOT / "api.py"):
        assert module.startswith(f"{FEATURE_PACKAGE}.application") or module == f"{FEATURE_PACKAGE}.contracts"
    for module in imports_of(FEATURE_ROOT / "contracts.py"):
        assert module.split(".")[0] in set(sys.stdlib_module_names)
    exported = {name: getattr(api, name) for name in api.__all__}
    for name, value in exported.items():
        if dataclasses.is_dataclass(value):
            assert not {field.name for field in dataclasses.fields(value)} & FORBIDDEN_PUBLIC_FIELDS, name
            continue
        hints = typing.get_type_hints(value)
        for hint in hints.values():
            assert "sqlalchemy" not in repr(hint).lower() and "session" not in repr(hint).lower(), name
            assert not repr(hint).startswith("<class 'app.features.risk_registry.domain"), name
    for name in ("approve_risk_flag", "create_risk_flag", "resolve_appeal_and_revoke_flag", "reconcile_deleted_entities"):
        assert name in api.__all__
    assert set(contracts.__dict__) >= {"RiskFlagDto", "AppealDto", "AccountRiskCheckDto"}


def test_runtime_code_has_no_queue_event_or_streaming_constructs() -> None:
    banned = (
        ("bro" + "ker"),
        ("web" + "socket"),
        ("event" + "source"),
        ("background" + "tasks"),
        ("streaming" + "response"),
        ("pub" + "/sub"),
        ("event" + "_bus"),
    )
    for path in feature_files():
        if path.parent.name == "tests":
            continue
        source = path.read_text(encoding="utf-8").lower()
        for word in banned:
            assert word not in source, f"{path.name}: {word}"


def test_router_is_http_only_and_exposes_only_public_routes() -> None:
    source = (FEATURE_ROOT / "web" / "router.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not names & {("JSON" + "Response"), ("HTTP" + "Exception"), ("ORJSON" + "Response"), "Exception", "AppException"}
    assert not any(isinstance(node, (ast.Try, ast.Raise)) for node in ast.walk(tree))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef):
            returns = ast.unparse(node.returns) if node.returns else ""
            assert returns.startswith("ApiResponse["), node.name
            assert "success_response" in ast.unparse(node), node.name
    routes = {(method, route.path) for route in router.routes for method in route.methods}
    assert routes == CONTRACT_ROUTES


def test_public_routes_declare_documented_status_codes() -> None:
    statuses = {route.path: route.status_code for route in router.routes}
    assert statuses["/appeals"] == 201
    assert statuses["/risk-checks/accounts"] in {None, 200}


def test_models_and_tables_are_owned_by_this_feature_only() -> None:
    sources = "\n".join(path.read_text(encoding="utf-8") for path in feature_files("infrastructure", "models"))
    assert "EntityModel" not in sources and "CaseModel" not in sources
    assert 'ForeignKey("entities' not in sources and 'ForeignKey("cases' not in sources
