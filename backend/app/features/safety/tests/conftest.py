from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.features.safety.tests.support import build_safety_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(build_safety_app(), raise_server_exceptions=False) as test_client:
        yield test_client
