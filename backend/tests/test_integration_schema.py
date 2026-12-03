import importlib
import pkgutil
import re
from pathlib import Path

import pytest
from sqlalchemy import Table

from app.features.casework.infrastructure.models.base import CaseworkBase
from app.features.risk_registry.infrastructure.models.base import RiskRegistryBase

PROJECT_ROOT = Path(__file__).parents[1]
SCHEMA_PATH = PROJECT_ROOT / "alembic" / "schema.sql"
MODEL_PACKAGES = (
    "app.features.casework.infrastructure.models",
    "app.features.risk_registry.infrastructure.models",
)
TABLE_PATTERN = re.compile(r"^CREATE TABLE (\w+) \(\n(.*?)\n\);", re.MULTILINE | re.DOTALL)
TABLE_CONSTRAINT_KEYWORDS = {"CHECK", "UNIQUE", "PRIMARY", "FOREIGN", "CONSTRAINT"}
TABLES_WITHOUT_FEATURE_MODEL = {"idempotency_keys"}


def split_top_level(body: str) -> list[str]:
    items: list[str] = []
    depth = 0
    current: list[str] = []
    for character in body:
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        if character == "," and depth == 0:
            items.append("".join(current).strip())
            current = []
        else:
            current.append(character)
    items.append("".join(current).strip())
    return [item for item in items if item]


def parse_schema() -> dict[str, dict[str, bool]]:
    tables: dict[str, dict[str, bool]] = {}
    for name, body in TABLE_PATTERN.findall(SCHEMA_PATH.read_text(encoding="utf-8")):
        columns: dict[str, bool] = {}
        for item in split_top_level(body):
            first_word = item.split()[0]
            if first_word.upper() in TABLE_CONSTRAINT_KEYWORDS:
                continue
            definition = " ".join(item.split()).upper()
            columns[first_word] = "NOT NULL" not in definition and "PRIMARY KEY" not in definition
        tables[name] = columns
    return tables


def model_tables() -> dict[str, Table]:
    for package_name in MODEL_PACKAGES:
        package = importlib.import_module(package_name)
        for module in pkgutil.iter_modules(package.__path__):
            importlib.import_module(f"{package_name}.{module.name}")
    return {**CaseworkBase.metadata.tables, **RiskRegistryBase.metadata.tables}


def test_every_schema_table_has_exactly_one_owning_model_except_core_idempotency() -> None:
    schema_tables = set(parse_schema())
    assert set(model_tables()) == schema_tables - TABLES_WITHOUT_FEATURE_MODEL
    assert not set(CaseworkBase.metadata.tables) & set(RiskRegistryBase.metadata.tables)


@pytest.mark.parametrize("table_name", sorted(set(parse_schema()) - TABLES_WITHOUT_FEATURE_MODEL))
def test_model_columns_and_nullability_match_schema(table_name: str) -> None:
    schema_columns = parse_schema()[table_name]
    table = model_tables()[table_name]
    assert {column.name for column in table.columns} == set(schema_columns)
    for column in table.columns:
        assert column.nullable == schema_columns[column.name], f"{table_name}.{column.name}"


def test_init_db_script_applies_the_schema_file_and_uses_configured_credentials() -> None:
    source = (PROJECT_ROOT / "scripts" / "init_db.py").read_text(encoding="utf-8")
    assert 'alembic" / "schema.sql"' in source
    assert "settings.database_host" in source
    assert "settings.database_password" in source
    assert SCHEMA_PATH.is_file()
    assert (PROJECT_ROOT / "alembic" / "upgrades" / "002_idempotency_and_versioning.sql").is_file()


def test_agent_integration_migration_adds_and_removes_exactly_the_two_json_columns() -> None:
    upgrades = PROJECT_ROOT / "alembic" / "upgrades"
    upgrade = " ".join((upgrades / "003_agent_integration.sql").read_text(encoding="utf-8").split())
    downgrade = " ".join((upgrades / "003_agent_integration.down.sql").read_text(encoding="utf-8").split())
    for script in (upgrade, downgrade):
        assert script.startswith("BEGIN;") and script.endswith("COMMIT;")
    assert re.findall(r"ALTER TABLE (\w+) ADD COLUMN IF NOT EXISTS (\w+) JSONB NOT NULL DEFAULT '\[\]'::jsonb;", upgrade) == [
        ("action_items", "sources"),
        ("evidence", "reader_notes"),
    ]
    assert re.findall(r"ALTER TABLE (\w+) DROP COLUMN IF EXISTS (\w+);", downgrade) == [
        ("evidence", "reader_notes"),
        ("action_items", "sources"),
    ]
    schema = parse_schema()
    assert schema["action_items"]["sources"] is False
    assert schema["evidence"]["reader_notes"] is False
