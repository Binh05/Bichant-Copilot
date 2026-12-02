import pytest

from app.core.config import Settings
from app.features.risk_registry.tests.support import build_test_settings


@pytest.fixture(autouse=True)
def risk_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = build_test_settings()
    for module in (
        "app.core.security",
        "app.core.rate_limit",
        "app.core.idempotency",
    ):
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    return settings
