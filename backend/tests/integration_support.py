from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from foundation_support import build_settings

from app.core.config import Settings
from app.core.db import get_engine, get_session_maker
from app.core.rate_limit import get_rate_limiter
from app.core.security import get_credential_registry
from app.platform.storage.local import get_file_storage

ALLOWED_ORIGIN = "https://app.example.test"
SETTINGS_MODULES = (
    "app.core.security",
    "app.core.rate_limit",
    "app.core.idempotency",
    "app.platform.storage.local",
    "app.main",
    "app.worker",
    "app.interfaces.mcp.checks",
)
CACHED_FACTORIES = (
    get_credential_registry,
    get_rate_limiter,
    get_engine,
    get_session_maker,
    get_file_storage,
)


def clear_factories() -> None:
    for factory in CACHED_FACTORIES:
        factory.cache_clear()


def install_settings(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Iterator[Settings]:
    for module in SETTINGS_MODULES:
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    monkeypatch.setattr("app.core.db.settings", settings)
    clear_factories()
    yield settings
    clear_factories()


def route_inventory(application: FastAPI) -> set[tuple[str, str]]:
    return {
        (method, context.path)
        for context in iter_route_contexts(application.routes)
        for method in (context.methods or ())
        if method != "HEAD"
    }


def local_storage_settings(root: Path) -> Settings:
    return build_settings(cors_allowed_origins=[ALLOWED_ORIGIN], storage_local_root=root)
