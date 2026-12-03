import pytest

from app.core.config import Settings
from app.features.investigation.tests.support import build_test_settings


@pytest.fixture(autouse=True)
def investigation_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = build_test_settings()
    monkeypatch.setattr("app.core.security.get_settings", lambda: settings)
    return settings
