import ast
import asyncio
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from foundation_support import (
    PARTNER_KEY,
    STAFF_READ_ONLY_TOKEN,
    STAFF_TOKEN,
    build_settings,
)
from integration_support import ALLOWED_ORIGIN, install_settings, route_inventory
from pydantic import ValidationError

from app import worker
from app.core.config import Settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import CASE_TOKEN_PREFIX
from app.features.casework.api import CaseDeletion, OrphanEntityDeletion
from app.features.casework.web.dependencies import (
    get_case_deletion_observer,
    get_runtime,
)
from app.features.risk_registry.api import RiskReconciliationDto
from app.main import (
    API_PREFIX,
    create_app,
    observe_case_deletion,
    provide_case_deletion_observer,
)
from app.platform.storage.local import get_file_storage

PROJECT_ROOT = Path(__file__).parents[1]
APP_ROOT = PROJECT_ROOT / "app"

DOCUMENTED_ENDPOINTS = {
    ("GET", "/emergency-checklist"),
    ("POST", "/scam-checks/message"),
    ("POST", "/scam-checks/image"),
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
    ("POST", "/cases/{case_id}/transactions"),
    ("PATCH", "/cases/{case_id}/transactions/{transaction_id}"),
    ("GET", "/cases/{case_id}/action-items"),
    ("PATCH", "/cases/{case_id}/action-items/{item_id}"),
    ("PUT", "/cases/{case_id}/narrative"),
    ("POST", "/cases/{case_id}/documents"),
    ("GET", "/cases/{case_id}/documents"),
    ("GET", "/cases/{case_id}/documents/{document_id}/content"),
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
    ("POST", "/risk-checks/accounts"),
    ("POST", "/appeals"),
}
ROOT_ENDPOINTS = {("GET", "/"), ("GET", "/health/live"), ("GET", "/health/ready")}
FILE_ENDPOINT = ("GET", f"{API_PREFIX}/files/{{token}}")
ACCOUNT_BODY = {"account_number": "970412345678", "bank_code": "VCB"}
CASE_TOKEN = f"{CASE_TOKEN_PREFIX}integration-token"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Settings]:
    yield from install_settings(
        monkeypatch,
        build_settings(cors_allowed_origins=[ALLOWED_ORIGIN], storage_local_root=tmp_path),
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app())


def assert_envelope(response, *, success: bool) -> dict:
    body = response.json()
    assert response.headers["content-type"].startswith("application/json")
    assert set(body) == {"success", "data", "error", "meta"}
    assert body["success"] is success
    assert body["meta"]["request_id"] == response.headers["X-Request-ID"]
    if success:
        assert body["error"] is None
    else:
        assert body["data"] is None
        assert set(body["error"]) == {"code", "message", "details"}
    return body


def test_route_inventory_contains_every_documented_endpoint_under_api_prefix(settings: Settings) -> None:
    inventory = route_inventory(create_app())
    expected = {(method, f"{API_PREFIX}{path}") for method, path in DOCUMENTED_ENDPOINTS}
    assert inventory == expected | ROOT_ENDPOINTS | {FILE_ENDPOINT}


def test_route_inventory_has_no_event_or_streaming_endpoints(settings: Settings) -> None:
    paths = {path for _, path in route_inventory(create_app())}
    assert not [path for path in paths if "event" in path or "stream" in path or "/ws" in path]


def test_health_stays_at_root_and_live_needs_no_database(client: TestClient) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert assert_envelope(response, success=True)["data"] == {"status": "alive"}
    assert client.get(f"{API_PREFIX}/health/live").status_code == 404


def test_readiness_reports_database_unavailable_with_envelope(client: TestClient) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert assert_envelope(response, success=False)["error"]["code"] == "DATABASE_UNAVAILABLE"


def test_mounted_safety_endpoint_succeeds_with_security_headers(client: TestClient) -> None:
    response = client.get(f"{API_PREFIX}/emergency-checklist", headers={"X-Request-ID": "request_12345678"})
    body = assert_envelope(response, success=True)
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "request_12345678"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    assert body["data"]["items"]


def test_mounted_scam_check_flags_withdrawal_fee(client: TestClient) -> None:
    response = client.post(f"{API_PREFIX}/scam-checks/message", json={"content": "Nộp phí để rút tiền"})
    body = assert_envelope(response, success=True)
    assert "WITHDRAWAL_FEE" in body["data"]["matched_patterns"]
    assert body["data"]["checked_by"] == "rules"


def test_validation_error_uses_envelope(client: TestClient) -> None:
    response = client.post(f"{API_PREFIX}/scam-checks/message", json={})
    body = assert_envelope(response, success=False)
    assert response.status_code == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_method_not_allowed_uses_envelope_and_allow_header(client: TestClient) -> None:
    response = client.delete(f"{API_PREFIX}/emergency-checklist")
    body = assert_envelope(response, success=False)
    assert response.status_code == 405
    assert body["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert "GET" in response.headers["Allow"]


def test_unknown_route_uses_envelope(client: TestClient) -> None:
    response = client.get(f"{API_PREFIX}/does-not-exist")
    body = assert_envelope(response, success=False)
    assert response.status_code == 404
    assert body["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_unexpected_error_uses_internal_envelope_without_leaking(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(_: object) -> None:
        raise RuntimeError("database password leaked")

    monkeypatch.setattr("app.features.safety.service.build_checklist", explode)
    response = client.get(f"{API_PREFIX}/emergency-checklist", headers={"X-Request-ID": "request_12345678"})
    body = assert_envelope(response, success=False)
    assert response.status_code == 500
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert body["meta"]["request_id"] == "request_12345678"
    assert "database password leaked" not in response.text


def test_invalid_request_id_is_replaced_consistently(client: TestClient) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "bad id with spaces"})
    body = assert_envelope(response, success=True)
    assert body["meta"]["request_id"].startswith("req_")


def test_cors_allows_configured_origin_without_credentials_or_wildcard(client: TestClient) -> None:
    response = client.options(
        f"{API_PREFIX}/cases",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Idempotency-Key",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert "access-control-allow-credentials" not in response.headers
    assert "X-Request-ID" in response.headers


def test_cors_rejects_unknown_origin(client: TestClient) -> None:
    response = client.get("/health/live", headers={"Origin": "https://evil.example.test"})
    assert "access-control-allow-origin" not in response.headers


def test_cors_is_absent_without_configured_origins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for _ in install_settings(monkeypatch, build_settings()):
        response = TestClient(create_app()).get("/health/live", headers={"Origin": ALLOWED_ORIGIN})
        assert "access-control-allow-origin" not in response.headers


def test_settings_reject_wildcard_cors_origin() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cors_allowed_origins=["*"])


def test_partner_route_requires_valid_partner_key(client: TestClient) -> None:
    missing = client.post(f"{API_PREFIX}/risk-checks/accounts", json=ACCOUNT_BODY)
    invalid = client.post(f"{API_PREFIX}/risk-checks/accounts", json=ACCOUNT_BODY, headers={"X-API-Key": "wrong"})
    staff_key = client.post(f"{API_PREFIX}/risk-checks/accounts", json=ACCOUNT_BODY, headers={"X-API-Key": STAFF_TOKEN})
    assert missing.status_code == 401
    assert assert_envelope(missing, success=False)["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert invalid.status_code == 401
    assert assert_envelope(invalid, success=False)["error"]["code"] == "INVALID_CREDENTIAL"
    assert staff_key.status_code == 401


def test_partner_route_passes_auth_and_reports_unconfigured_database(client: TestClient) -> None:
    response = client.post(
        f"{API_PREFIX}/risk-checks/accounts",
        json=ACCOUNT_BODY,
        headers={"X-API-Key": PARTNER_KEY},
    )
    assert response.status_code == 503
    assert assert_envelope(response, success=False)["error"]["code"] == "DATABASE_UNAVAILABLE"


def test_staff_route_requires_bearer_token_and_scope(client: TestClient) -> None:
    missing = client.get(f"{API_PREFIX}/console/cases")
    partner_key = client.get(f"{API_PREFIX}/console/cases", headers={"Authorization": f"Bearer {PARTNER_KEY}"})
    read_only = client.post(
        f"{API_PREFIX}/console/risk-flags",
        headers={"Authorization": f"Bearer {STAFF_READ_ONLY_TOKEN}", "Idempotency-Key": "idempotency-key-1"},
        json={
            "entity_id": "0b7f4b5c-5d89-4d26-87bb-7df33c0633df",
            "risk_level": "high",
            "reason_codes": ["MULTIPLE_REPORTS"],
            "expires_at": None,
            "component_version": "sha256:abc",
        },
    )
    assert missing.status_code == 401
    assert missing.headers["WWW-Authenticate"] == "Bearer"
    assert assert_envelope(missing, success=False)["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert partner_key.status_code == 401
    assert read_only.status_code == 403
    assert assert_envelope(read_only, success=False)["error"]["code"] == "INSUFFICIENT_SCOPE"


def test_staff_route_with_valid_token_reaches_feature_and_fails_inside_envelope(client: TestClient) -> None:
    response = client.get(f"{API_PREFIX}/console/cases", headers={"Authorization": f"Bearer {STAFF_TOKEN}"})
    assert response.status_code in {500, 503}
    assert assert_envelope(response, success=False)["error"]["code"] in {
        "INTERNAL_SERVER_ERROR",
        "DATABASE_UNAVAILABLE",
    }


def test_case_route_requires_case_token(client: TestClient) -> None:
    response = client.get(f"{API_PREFIX}/cases/0b7f4b5c-5d89-4d26-87bb-7df33c0633df")
    assert response.status_code == 401
    assert assert_envelope(response, success=False)["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_signed_file_url_generated_by_storage_resolves_on_mounted_app(client: TestClient) -> None:
    storage = get_file_storage()
    payload = b"%PDF-1.7 integration"
    key = asyncio.run(storage.put("document", payload, "pdf"))
    signed = storage.signed_access(key, download_name="report.pdf")
    assert signed.url.startswith(f"{API_PREFIX}/files/")
    response = client.get(signed.url)
    assert response.status_code == 200
    assert response.content == payload
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    rejected = client.get(f"{API_PREFIX}/files/not-a-token")
    assert rejected.status_code == 404
    assert assert_envelope(rejected, success=False)["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_import_and_liveness_work_without_any_configured_provider(tmp_path: Path) -> None:
    script = (
        "from fastapi.testclient import TestClient\n"
        "import app.main\n"
        "response = TestClient(app.main.app).get('/health/live')\n"
        "print(response.status_code, response.json()['success'])\n"
    )
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DATABASE_", "S3_", "STAFF_", "PARTNER_", "MCP_"))
        and key not in {"SIGNING_SECRET", "ENTITY_FINGERPRINT_SECRET", "CORS_ALLOWED_ORIGINS"}
    }
    environment["PYTHONPATH"] = str(PROJECT_ROOT)
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=environment,
        capture_output=True,        check=False,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr[-500:]
    assert result.stdout.strip() == "200 True"


def imported_feature_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app.features")
    ]


def test_composition_root_worker_and_mcp_only_use_public_feature_surfaces() -> None:
    allowed_router_modules = {
        "app.features.safety.router",
        "app.features.casework.web.router",
        "app.features.casework.web.dependencies",
        "app.features.investigation.web.router",
        "app.features.risk_registry.web.router",
    }
    for module in imported_feature_modules(APP_ROOT / "main.py"):
        assert module in allowed_router_modules, module
    boundary_files = [APP_ROOT / "worker.py", *(APP_ROOT / "interfaces").rglob("*.py")]
    for path in boundary_files:
        for module in imported_feature_modules(path):
            assert module.endswith(".api"), f"{path} imports {module}"


def production_modules(root: Path) -> Iterator[Path]:
    for path in root.rglob("*.py"):
        if "tests" not in path.parts and "__pycache__" not in path.parts:
            yield path


def test_deletion_reconciliation_adds_no_dependency_cycle() -> None:
    features = APP_ROOT / "features"
    for path in production_modules(features / "casework"):
        for module in imported_feature_modules(path):
            assert not module.startswith(("app.features.risk_registry", "app.features.investigation")), path
    for path in production_modules(features / "risk_registry"):
        for module in imported_feature_modules(path):
            assert module.startswith("app.features.risk_registry") or module == "app.features.casework.api", path
    for module_name in ("worker.py",):
        tree = ast.parse((APP_ROOT / module_name).read_text(encoding="utf-8"))
        imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
        assert "app.main" not in imported
    for path in (*production_modules(APP_ROOT / "core"), *production_modules(APP_ROOT / "platform")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
        assert not imported & {"app.main", "app.worker"}, path


class DeletionWorld:
    def __init__(self) -> None:
        self.events: list[tuple[str, tuple[UUID, ...]]] = []
        self.approved_flags: dict[UUID, str] = {}
        self.orphans: tuple[UUID, ...] = ()
        self.purge_failure: AppException | None = None
        self.reconcile_failure: Exception | None = None
        self.orphan_failure: Exception | None = None
        self.affected: tuple[UUID, ...] = ()

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def purge(runtime: object, case_id: UUID, token: str) -> CaseDeletion:
            self.events.append(("purge", self.affected))
            if self.purge_failure is not None:
                raise self.purge_failure
            return CaseDeletion(case_id=case_id, affected_entity_ids=self.affected)

        async def reconcile(entity_ids: object) -> RiskReconciliationDto:
            ids = tuple(entity_ids)
            self.events.append(("reconcile", ids))
            if self.reconcile_failure is not None:
                raise self.reconcile_failure
            revoked = []
            for entity_id in ids:
                if self.approved_flags.get(entity_id) == "approved":
                    self.approved_flags[entity_id] = "revoked"
                    revoked.append(uuid4())
            return RiskReconciliationDto(revoked_flag_ids=tuple(revoked), orphan_entity_ids=self.orphans)

        async def delete_orphans(entity_ids: object) -> OrphanEntityDeletion:
            ids = tuple(entity_ids)
            self.events.append(("orphans", ids))
            if self.orphan_failure is not None:
                raise self.orphan_failure
            return OrphanEntityDeletion(deleted_entity_ids=ids, skipped_entity_ids=(), deleted_count=len(ids))

        monkeypatch.setattr("app.features.casework.application.delete_case.delete_case", purge)
        monkeypatch.setattr(worker, "reconcile_deleted_entities", reconcile)
        monkeypatch.setattr(worker, "delete_orphan_entities", delete_orphans)


@pytest.fixture
def deletion_world(monkeypatch: pytest.MonkeyPatch) -> DeletionWorld:
    world = DeletionWorld()
    world.install(monkeypatch)
    return world


@pytest.fixture
def deletion_client(settings: Settings, deletion_world: DeletionWorld) -> TestClient:
    application = create_app()
    application.dependency_overrides[get_runtime] = lambda: object()
    return TestClient(application)


def delete_case_request(client: TestClient):
    return client.delete(
        f"{API_PREFIX}/cases/{uuid4()}",
        headers={"Authorization": f"Bearer {CASE_TOKEN}"},
    )


def test_mounted_app_registers_the_composition_observer_for_manual_delete(settings: Settings) -> None:
    application = create_app()
    provider = application.dependency_overrides[get_case_deletion_observer]
    assert provider is provide_case_deletion_observer
    assert provider() is observe_case_deletion
    assert get_case_deletion_observer() is not observe_case_deletion


def test_manual_delete_purges_then_reconciles_then_deletes_orphans(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    affected = (uuid4(), uuid4(), uuid4())
    orphans = affected[1:]
    deletion_world.affected = affected
    deletion_world.orphans = orphans
    response = delete_case_request(deletion_client)
    assert response.status_code == 200
    assert assert_envelope(response, success=True)["data"] == {"deleted": True}
    assert deletion_world.events == [("purge", affected), ("reconcile", affected), ("orphans", orphans)]
    assert all(str(entity_id) not in response.text for entity_id in affected)


def test_manual_delete_revokes_unsupported_flag_before_responding(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    lost, kept = uuid4(), uuid4()
    deletion_world.affected = (lost,)
    deletion_world.approved_flags = {lost: "approved", kept: "approved"}
    response = delete_case_request(deletion_client)
    assert response.status_code == 200
    assert deletion_world.approved_flags == {lost: "revoked", kept: "approved"}
    assert [name for name, _ in deletion_world.events] == ["purge", "reconcile"]


def test_manual_delete_without_affected_entities_makes_no_reconcile_or_orphan_calls(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    response = delete_case_request(deletion_client)
    assert response.status_code == 200
    assert deletion_world.events == [("purge", ())]


def test_manual_delete_skips_orphan_deletion_when_none_are_orphaned(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    deletion_world.affected = (uuid4(),)
    response = delete_case_request(deletion_client)
    assert response.status_code == 200
    assert [name for name, _ in deletion_world.events] == ["purge", "reconcile"]


def test_failed_deletion_triggers_no_reconcile_or_orphan_callbacks(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    deletion_world.affected = (uuid4(),)
    deletion_world.orphans = deletion_world.affected
    deletion_world.purge_failure = AppException(ErrorCode.STORAGE_DELETE_FAILED)
    response = delete_case_request(deletion_client)
    assert response.status_code == 503
    assert assert_envelope(response, success=False)["error"]["code"] == "STORAGE_DELETE_FAILED"
    assert deletion_world.events == [("purge", deletion_world.affected)]


def test_reconcile_app_exception_uses_global_envelope_and_skips_orphan_deletion(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    deletion_world.affected = (uuid4(),)
    deletion_world.orphans = deletion_world.affected
    deletion_world.reconcile_failure = AppException(ErrorCode.SERVICE_UNAVAILABLE)
    response = delete_case_request(deletion_client)
    assert response.status_code == 503
    assert assert_envelope(response, success=False)["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert [name for name, _ in deletion_world.events] == ["purge", "reconcile"]


def test_orphan_deletion_app_exception_uses_global_envelope(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    deletion_world.affected = (uuid4(),)
    deletion_world.orphans = deletion_world.affected
    deletion_world.orphan_failure = AppException(ErrorCode.DATABASE_UNAVAILABLE)
    response = delete_case_request(deletion_client)
    assert response.status_code == 503
    assert assert_envelope(response, success=False)["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert [name for name, _ in deletion_world.events] == ["purge", "reconcile", "orphans"]


def test_unexpected_reconcile_error_is_not_swallowed_and_does_not_leak(
    deletion_client: TestClient,
    deletion_world: DeletionWorld,
) -> None:
    deletion_world.affected = (uuid4(),)
    deletion_world.reconcile_failure = RuntimeError("provider detail 970412345678")
    response = delete_case_request(deletion_client)
    assert response.status_code == 500
    assert assert_envelope(response, success=False)["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "provider detail" not in response.text and "970412345678" not in response.text


def test_runtime_has_no_queue_event_sse_or_websocket_modules() -> None:
    forbidden = ("celery", "kafka", "redis", "websockets", "sse_starlette", "aio_pika", "dramatiq")
    for path in APP_ROOT.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
            for name in names:
                assert name.split(".")[0] not in forbidden, f"{path} imports {name}"
