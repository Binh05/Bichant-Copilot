import pytest
from acceptance_support import limited_stack, stack
from foundation_support import build_settings

from app.core.config import Settings

__all__ = ["foundation_settings", "limited_stack", "stack"]


@pytest.fixture
def foundation_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = build_settings()
    for module in (
        "app.core.security",
        "app.core.rate_limit",
        "app.core.idempotency",
        "app.platform.storage.local",
    ):
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    return settings
