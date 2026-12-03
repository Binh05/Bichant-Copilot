import ast
import dataclasses
import io
import sys
import tokenize
import typing
from pathlib import Path

from app.features.investigation import api, contracts
from app.features.investigation.web.router import router

FEATURE_ROOT = Path(__file__).parents[1]
FEATURE_PACKAGE = "app.features.investigation"
FORBIDDEN_FILE_NAMES = {"service.py", "repo.py", "schemas.py", "models.py", "events.py"}
ALLOWED_FOREIGN_MODULES = {"app.features.casework.api", "app.features.risk_registry.api"}
FOREIGN_IMPORTERS = {
    "application": {
        "ports.py",
        "mapping.py",
        "scanning.py",
        "list_flags.py",
        "list_appeals.py",
        "create_flag.py",
        "decide_flag.py",
        "decide_appeal.py",
        "flag_views.py",
    },
    "infrastructure": {"casework_gateway.py", "risk_registry_gateway.py"},
}
CONTRACT_ROUTES = {
    ("GET", "/console/cases"),
    ("GET", "/console/cases/{case_id}"),
    ("GET", "/console/cases/{case_id}/component"),
    ("POST", "/console/cases/{case_id}/component/brief"),
    ("GET", "/console/risk-flags"),
    ("POST", "/console/risk-flags"),
    ("POST", "/console/risk-flags/{flag_id}/approve"),
    ("POST", "/console/risk-flags/{flag_id}/reject"),
    ("POST", "/console/risk-flags/{flag_id}/revoke"),
    ("GET", "/console/appeals"),
    ("POST", "/console/appeals/{appeal_id}/resolve"),
    ("POST", "/console/appeals/{appeal_id}/reject"),
}
AGENT_LIBRARY = "giovang_agent"
LIBRARY_IMPORTERS = {"infrastructure/agent_brief.py"}
PLATFORM_IMPORTS = {"infrastructure/agent_brief.py": {"app.platform.llm.runner"}}
FORBIDDEN_RUNTIME_WORDS = (("kaf" "ka"), ("out" "box"), ("cel" "ery"), ("rabbit" "mq"), ("web" "socket"), ("event" "_bus"), ("streaming" "response"))
FORBIDDEN_STORAGE_WORDS = ("sqlalchemy", "asyncsession", "select(", "get_db_session")


def feature_files(*parts: str) -> list[Path]:
    root = FEATURE_ROOT.joinpath(*parts)
    return [path for path in root.rglob("*.py") if "__pycache__" not in path.parts]


def runtime_files() -> list[Path]:
    return [path for path in feature_files() if "tests" not in path.relative_to(FEATURE_ROOT).parts]


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_structure_is_feature_level_ddd_lite_without_aggregate_files() -> None:
    for relative in (
        "api.py",
        "contracts.py",
        "web/router.py",
        "web/schemas",
        "application",
        "domain",
        "infrastructure",
        "tests",
    ):
        assert (FEATURE_ROOT / relative).exists(), relative
    assert not {path.name for path in FEATURE_ROOT.rglob("*.py")} & FORBIDDEN_FILE_NAMES
    assert not (FEATURE_ROOT / "infrastructure" / "models").exists()
    assert not (FEATURE_ROOT / "scoring.py").exists()
    for path in FEATURE_ROOT.rglob("*.py"):
        if path.name != "__init__.py" and "__pycache__" not in path.parts:
            assert path.stat().st_size > 0, path.name


def test_foreign_imports_are_limited_to_two_public_facades() -> None:
    seen: dict[str, set[str]] = {}
    for path in feature_files():
        relative = path.relative_to(FEATURE_ROOT)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(alias.name.startswith("app.features.") for alias in node.names), path.name
            if not isinstance(node, ast.ImportFrom) or not node.module or not node.module.startswith("app.features."):
                continue
            owner = node.module.split(".")[2]
            if owner == "investigation":
                continue
            assert node.module in ALLOWED_FOREIGN_MODULES, f"{path.name}: {node.module}"
            layer = relative.parts[0]
            if layer != "tests":
                assert layer in FOREIGN_IMPORTERS, f"{relative}"
                assert path.name in FOREIGN_IMPORTERS[layer], f"{relative}"
            seen.setdefault(layer, set()).add(path.name)
    assert "web" not in seen and "domain" not in seen
    assert seen["application"] == FOREIGN_IMPORTERS["application"]
    assert seen["infrastructure"] == FOREIGN_IMPORTERS["infrastructure"]
    assert (FEATURE_ROOT / "contracts.py").read_text(encoding="utf-8").count("app.features") == 0


def test_no_forbidden_modules_or_interfaces_are_imported() -> None:
    for path in runtime_files():
        relative = path.relative_to(FEATURE_ROOT).as_posix()
        for module in imports_of(path):
            assert not module.startswith("app.interfaces"), path.name
            assert not module.startswith("app.agent"), path.name
            assert not module.startswith("app.core.db"), path.name
            if module.startswith("app.platform"):
                assert module in PLATFORM_IMPORTS.get(relative, set()), f"{relative}: {module}"
            if module.split(".")[0] == AGENT_LIBRARY:
                assert relative in LIBRARY_IMPORTERS, f"{relative}: {module}"


def test_domain_is_pure_python() -> None:
    allowed_roots = set(sys.stdlib_module_names)
    for path in feature_files("domain"):
        for module in imports_of(path):
            root = module.split(".")[0]
            assert root in allowed_roots or module.startswith(f"{FEATURE_PACKAGE}.domain"), f"{path.name}: {module}"
            for outer in ("contracts", "application", "web", "infrastructure", "api"):
                assert module != f"{FEATURE_PACKAGE}.{outer}" and not module.startswith(f"{FEATURE_PACKAGE}.{outer}."), (
                    f"{path.name}: {module}"
                )


def test_layers_depend_in_one_direction() -> None:
    for path in feature_files("web"):
        for module in imports_of(path):
            assert not module.startswith(f"{FEATURE_PACKAGE}.infrastructure"), f"{path.name}: {module}"
            assert not module.startswith("app.features.casework"), path.name
            assert not module.startswith("app.features.risk_registry"), path.name
    for path in feature_files("application"):
        for module in imports_of(path):
            assert not module.startswith(f"{FEATURE_PACKAGE}.web"), f"{path.name}: {module}"
            if module.startswith(f"{FEATURE_PACKAGE}.infrastructure"):
                assert path.name == "composition.py", f"{path.name}: {module}"
    for path in feature_files("infrastructure"):
        for module in imports_of(path):
            assert not module.startswith(f"{FEATURE_PACKAGE}.web"), f"{path.name}: {module}"
            assert not module.startswith(f"{FEATURE_PACKAGE}.application"), f"{path.name}: {module}"


def test_runtime_has_no_persistence_queue_or_event_constructs() -> None:
    for path in runtime_files():
        source = path.read_text(encoding="utf-8").lower()
        for word in FORBIDDEN_RUNTIME_WORDS + FORBIDDEN_STORAGE_WORDS:
            assert word not in source, f"{path.name}: {word}"
        assert ("agent" "_events") not in source and "/ev" "ents" not in source


def test_api_is_a_thin_facade_over_dtos() -> None:
    for module in imports_of(FEATURE_ROOT / "api.py"):
        assert module.startswith(f"{FEATURE_PACKAGE}.application") or module == f"{FEATURE_PACKAGE}.contracts"
    stdlib = set(sys.stdlib_module_names)
    for module in imports_of(FEATURE_ROOT / "contracts.py"):
        assert module.split(".")[0] in stdlib
    for name in api.__all__:
        value = getattr(api, name)
        if dataclasses.is_dataclass(value):
            continue
        for hint in typing.get_type_hints(value).values():
            text = repr(hint).lower()
            assert "sqlalchemy" not in text and "session" not in text and "fastapi" not in text
    assert set(contracts.__dict__) >= {"QueueItemDto", "ComponentDto", "BriefDto", "RiskFlagViewDto", "AppealViewDto"}


def test_router_is_http_only_and_exposes_exactly_the_contract_routes() -> None:
    source = (FEATURE_ROOT / "web" / "router.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not names & {"JSON" + "Response", "HTTP" + "Exception", "ORJSON" + "Response", "Response", "Exception", "AppException"}
    assert not any(isinstance(node, (ast.Try, ast.Raise)) for node in ast.walk(tree))
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)]
    assert len(functions) == len(CONTRACT_ROUTES)
    for node in functions:
        returns = ast.unparse(node.returns) if node.returns else ""
        assert returns.startswith("ApiResponse["), node.name
        assert "success_response" in ast.unparse(node), node.name
    routes = {(method, route.path) for route in router.routes for method in route.methods}
    assert routes == CONTRACT_ROUTES
    statuses = {(next(iter(route.methods)), route.path): route.status_code for route in router.routes}
    assert statuses[("POST", "/console/risk-flags")] == 201


def test_every_route_declares_a_staff_scope_dependency() -> None:
    expected = {
        "/console/cases": "console_reader",
        "/console/cases/{case_id}": "console_reader",
        "/console/cases/{case_id}/component": "console_reader",
        "/console/cases/{case_id}/component/brief": "console_reader",
        "/console/risk-flags": "risk_reviewer",
        "/console/risk-flags/{flag_id}/approve": "risk_reviewer",
        "/console/risk-flags/{flag_id}/reject": "risk_reviewer",
        "/console/risk-flags/{flag_id}/revoke": "risk_reviewer",
        "/console/appeals": "appeal_reviewer",
        "/console/appeals/{appeal_id}/resolve": "appeal_reviewer",
        "/console/appeals/{appeal_id}/reject": "appeal_reviewer",
    }
    from app.features.investigation.web import dependencies

    guards = {
        dependencies.console_reader: "console_reader",
        dependencies.risk_reviewer: "risk_reviewer",
        dependencies.appeal_reviewer: "appeal_reviewer",
    }
    for route in router.routes:
        found = {guards[item.call] for item in route.dependant.dependencies if item.call in guards}
        assert len(found) == 1, route.path
        assert found == {expected[route.path]}, route.path


def test_urgent_score_has_no_formula_in_runtime_code() -> None:
    for path in runtime_files():
        names = {node.id for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, ast.Name)}
        assert not names & {"compute_urgent_score", "calculate_urgent_score", "score_case"}, path.name
        assert "unconfigured" not in path.read_text(encoding="utf-8").lower(), path.name


def test_source_has_no_comments_or_docstrings() -> None:
    for path in feature_files():
        source = path.read_text(encoding="utf-8")
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                assert token.string.startswith(("# noqa", "# type: ignore")), f"{path.name}: {token.string}"
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                body = node.body
                has_docstring = bool(
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                )
                assert not has_docstring, f"{path.name} has a docstring"


def test_money_fields_are_integers_never_floats() -> None:
    for path in runtime_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            assert not (isinstance(node, ast.Name) and node.id == "float"), f"{path.name} uses float"
            assert not (
                isinstance(node, ast.Constant) and isinstance(node.value, float)
            ), f"{path.name} contains a float literal"
