import ast
import io
import tokenize
from pathlib import Path


APP_ROOT = Path(__file__).parents[1] / "app"
_ALLOWED_DIRECTIVES = ("# noqa", "# type: ignore")
_PROHIBITED_RUNTIME_TERMS = (
    "agent_events",
    "app.core.events",
    "celery",
    "dramatiq",
    "kafka",
    "outbox",
    "rabbitmq",
    "redis streams",
)


def python_files() -> list[Path]:
    return [
        path
        for path in APP_ROOT.rglob("*.py")
        if "__pycache__" not in path.parts
    ]


def test_runtime_has_no_prohibited_messaging_artifacts() -> None:
    assert not (APP_ROOT / "core" / "events.py").exists()
    for path in python_files():
        source = path.read_text(encoding="utf-8").lower()
        for term in _PROHIBITED_RUNTIME_TERMS:
            assert term not in source, f"{path} contains {term}"


def test_features_only_import_other_features_through_api() -> None:
    features_root = APP_ROOT / "features"
    for path in features_root.rglob("*.py"):
        relative_parts = path.relative_to(features_root).parts
        if len(relative_parts) < 2:
            continue
        owner = relative_parts[0]
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            parts = node.module.split(".")
            if len(parts) < 3 or parts[:2] != ["app", "features"]:
                continue
            target = parts[2]
            if target != owner:
                assert parts[3:] == ["api"], f"{path} imports {node.module}"


def test_source_has_no_explanatory_comments_or_docstrings() -> None:
    for path in python_files():
        source = path.read_text(encoding="utf-8")
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        comments = [
            token.string
            for token in tokens
            if token.type == tokenize.COMMENT
            and not token.string.startswith(_ALLOWED_DIRECTIVES)
        ]
        assert not comments, f"{path} contains comments"

        tree = ast.parse(source)
        nodes = [tree, *ast.walk(tree)]
        for node in nodes:
            if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = node.body
            has_docstring = bool(
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            )
            assert not has_docstring, f"{path} contains a docstring"


def test_response_construction_is_centralized() -> None:
    allowed = APP_ROOT / "core" / "exception_handlers.py"
    for path in python_files():
        source = path.read_text(encoding="utf-8")
        if path != allowed:
            assert "JSONResponse" not in source, f"{path} creates JSONResponse"
            assert "HTTPException" not in source, f"{path} raises HTTPException"
