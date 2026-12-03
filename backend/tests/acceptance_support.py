import json
import struct
import zlib
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from foundation_support import (
    PARTNER_KEY,
    STAFF_READ_ONLY_TOKEN,
    STAFF_TOKEN,
    build_settings,
)
from httpx import Response
from integration_support import ALLOWED_ORIGIN, install_settings

from app.core.config import Settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import entity_fingerprint
from app.features.casework.application.runtime import Runtime as CaseworkRuntime
from app.features.casework.infrastructure.tokens import HmacTokenIssuer
from app.features.casework.tests.fakes import World as CaseworkWorld
from app.features.casework.tests.fakes import build_world as build_casework_world
from app.features.casework.web.dependencies import (
    get_runtime as casework_runtime_dependency,
)
from app.features.risk_registry.application.runtime import Runtime as RegistryRuntime
from app.features.risk_registry.infrastructure.casework_gateway import (
    CaseworkSupportGateway,
)
from app.features.risk_registry.tests.fakes import MemoryScope as RegistryScope
from app.features.risk_registry.tests.fakes import MemoryStore as RegistryStore
from app.features.risk_registry.web.dependencies import (
    get_runtime as registry_runtime_dependency,
)
from app.main import API_PREFIX, create_app
from app.platform.llm.schemas import (
    VisionCaseReading,
    VisionExtraction,
    VisionImage,
    VisionText,
)

ENVELOPE_KEYS = {"success", "data", "error", "meta"}
CONSENT = {"accepted": True, "version": "2026-11-29"}
ACCOUNT_NUMBER = "970412345678"
OTHER_ACCOUNT_NUMBER = "970499998888"
BANK_CODE = "VCB"
LAN_VECTOR = (
    ("outgoing", 200_000, "2026-11-29T14:05:00+07:00", "FT0001"),
    ("incoming", 260_000, "2026-11-29T14:12:00+07:00", "FT0002"),
    ("outgoing", 1_500_000, "2026-11-29T14:20:00+07:00", "FT0003"),
    ("outgoing", 5_000_000, "2026-11-29T14:48:00+07:00", "FT0004"),
)
LAN_LOSS_VND = 6_440_000
REQUIRED_FIELD_KEYS = ("victim.full_name", "victim.phone", "recipient.account_number")
REASON_CODES = ["MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"]
RISK_ONLY_TOKEN = "staff-risk-token-" + "k" * 32
APPEAL_ONLY_TOKEN = "staff-appeal-token-" + "a" * 32
MCP_KEY = "mcp-client-key-" + "m" * 32
STAFF_HEADERS = {"Authorization": f"Bearer {STAFF_TOKEN}"}
READ_ONLY_HEADERS = {"Authorization": f"Bearer {STAFF_READ_ONLY_TOKEN}"}
PARTNER_HEADERS = {"X-API-Key": PARTNER_KEY}


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_SALT_CHUNK = b"gvDt"


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    checksum = zlib.crc32(body, zlib.crc32(kind))
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)


def png_bytes(salt: bytes = b"", width: int = 64, height: int = 48) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    scanlines = (b"\x00" + b"\x7f" * (width * 3)) * height
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + _png_chunk(PNG_SALT_CHUNK, salt)
        + _png_chunk(b"IDAT", zlib.compress(scanlines))
        + _png_chunk(b"IEND", b"")
    )


def _jpeg_segment(marker: int, body: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(body) + 2) + body


def jpeg_bytes(salt: bytes = b"", width: int = 64, height: int = 48) -> bytes:
    jfif = b"JFIF\x00" + b"\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    quantization = b"\x00" + b"\x01" * 64
    frame = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    huffman = b"\x00" + b"\x01" + b"\x00" * 15 + b"\x00"
    scan = b"\x03\x01\x00\x02\x00\x03\x00\x00\x3f\x00"
    entropy = b"\x3f" + salt.replace(b"\xff", b"\xff\x00")
    return (
        b"\xff\xd8"
        + _jpeg_segment(0xE0, jfif)
        + _jpeg_segment(0xDB, quantization)
        + _jpeg_segment(0xC0, frame)
        + _jpeg_segment(0xC4, huffman)
        + _jpeg_segment(0xDA, scan)
        + entropy
        + b"\xff\xd9"
    )


def vision_payload(
    *,
    transactions: tuple[tuple[str, int, str, str], ...] = LAN_VECTOR,
    account_number: str = ACCOUNT_NUMBER,
    victim_name: str = "Nguyen Thi Lan",
    victim_phone: str = "0912 345 678",
) -> VisionExtraction:
    payload: dict[str, Any] = {
        "fields": [
            {"field_key": "victim.full_name", "value": victim_name, "confidence": 0.9},
            {"field_key": "victim.phone", "value": victim_phone, "confidence": 0.8},
            {"field_key": "incident.summary", "value": "Bi yeu cau nop phi rut tien", "confidence": 0.7},
        ],
        "transactions": [
            {
                "direction": direction,
                "amount_vnd": amount,
                "occurred_at": occurred_at,
                "transaction_code": code,
                "bank_name": "Vietcombank",
                "counterparty_name": "NGUYEN VAN B",
                "counterparty_account": {"account_number": account_number, "bank_code": BANK_CODE},
                "confidence": 0.9,
            }
            for direction, amount, occurred_at, code in transactions
        ],
    }
    return VisionExtraction.model_validate(json.loads(json.dumps(payload)))


class ScriptedVision:
    def __init__(self) -> None:
        self.scripts: dict[bytes, VisionExtraction | AppException] = {}
        self.calls: list[tuple[tuple[int, str], ...]] = []
        self.unscripted: VisionExtraction | AppException | None = None
        self.delegate: Any = None

    def script(self, image: bytes, output: VisionExtraction | AppException) -> None:
        self.scripts[image] = output

    async def read_case(
        self,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText] = (),
    ) -> VisionCaseReading:
        self.calls.append(tuple((len(image.data), image.mime_type) for image in images))
        if self.delegate is not None:
            return await self.delegate.read_case(case_id, images, new_ids, texts)
        items: dict[str, VisionExtraction] = {}
        for image in images:
            if image.evidence_id not in new_ids:
                continue
            output = self.scripts.get(image.data, self.unscripted)
            if output is None:
                raise AppException(ErrorCode.MODEL_UNAVAILABLE)
            if isinstance(output, AppException):
                raise output
            items[image.evidence_id] = output
        return VisionCaseReading(items=items)


def assert_envelope(response: Response) -> dict[str, Any]:
    assert response.headers["content-type"].split(";")[0] == "application/json", response.headers["content-type"]
    body = response.json()
    assert set(body) == ENVELOPE_KEYS, body
    assert isinstance(body["success"], bool)
    assert set(body["meta"]) == {"request_id"}
    assert body["meta"]["request_id"] == response.headers["X-Request-ID"]
    if body["success"]:
        assert body["error"] is None
        assert response.status_code < 400
    else:
        assert body["data"] is None
        assert set(body["error"]) == {"code", "message", "details"}
        assert isinstance(body["error"]["details"], list)
        assert response.status_code >= 400
    return body


def error_code(response: Response) -> str:
    body = assert_envelope(response)
    assert body["success"] is False, body
    return str(body["error"]["code"])


def data_of(response: Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    body = assert_envelope(response)
    assert body["success"] is True
    return body["data"]


@dataclass
class Victim:
    platform: "Platform"
    case_id: str
    token: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    @property
    def client(self) -> TestClient:
        return self.platform.client

    def path(self, suffix: str = "") -> str:
        return f"{API_PREFIX}/cases/{self.case_id}{suffix}"

    def call(self, method: str, suffix: str = "", *, key: str | None = None, **kwargs: Any) -> Response:
        headers = {**self.headers, **kwargs.pop("headers", {})}
        if key is not None:
            headers["Idempotency-Key"] = key
        return self.client.request(method, self.path(suffix), headers=headers, **kwargs)

    def upload(self, *images: bytes, content_type: str = "image/png") -> Response:
        files = [("files", (f"shot-{index}.png", data, content_type)) for index, data in enumerate(images)]
        return self.call("POST", "/evidence/images", files=files)

    def process(self, key: str = "process-key-0001") -> Response:
        return self.call("POST", "/processing", key=key)

    def review(self) -> dict[str, Any]:
        return data_of(self.call("GET", "/review"))

    def field(self, key: str) -> dict[str, Any]:
        matches = [item for item in self.review()["fields"] if item["field_key"] == key and item["status"] != "rejected"]
        assert matches, key
        return dict(matches[0])

    def confirm_field(self, field_item: dict[str, Any]) -> Response:
        return self.call(
            "PATCH",
            f"/fields/{field_item['id']}",
            json={"action": "confirm"},
            headers={"If-Match": f'"{field_item["version"]}"'},
        )

    def confirm_transaction(self, transaction: dict[str, Any], **changes: Any) -> Response:
        return self.call(
            "PATCH",
            f"/transactions/{transaction['id']}",
            json={"confirm": True, **changes},
            headers={"If-Match": f'"{transaction["version"]}"'},
        )

    def confirm_required_fields(self) -> None:
        for key in REQUIRED_FIELD_KEYS:
            assert self.confirm_field(self.field(key)).status_code == 200

    def confirm_required_fields_except(self, *skipped: str) -> None:
        for key in REQUIRED_FIELD_KEYS:
            if key not in skipped:
                assert self.confirm_field(self.field(key)).status_code == 200

    def confirm_transactions(self, *, only_amounts: set[int] | None = None) -> None:
        for transaction in self.review()["transactions"]:
            if only_amounts is not None and transaction["amount_vnd"] not in only_amounts:
                continue
            assert self.confirm_transaction(transaction).status_code == 200

    def finish(self, *, only_amounts: set[int] | None = None) -> Response:
        self.confirm_required_fields()
        self.confirm_transactions(only_amounts=only_amounts)
        return self.call("POST", "/confirm")

    def delete(self) -> Response:
        return self.call("DELETE")


@dataclass
class Platform:
    app: FastAPI
    client: TestClient
    casework: CaseworkWorld
    runtime: CaseworkRuntime
    registry_store: RegistryStore
    registry_runtime: RegistryRuntime
    vision: ScriptedVision
    settings: Settings
    counter: int = 0
    images: dict[str, bytes] = field(default_factory=dict)

    def create_case(self, *, role: str = "victim", key: str | None = None) -> Victim:
        self.counter += 1
        response = self.client.post(
            f"{API_PREFIX}/cases",
            json={"reporter_role": role, "helper_info": None, "consent": CONSENT},
            headers={"Idempotency-Key": key or f"create-key-{self.counter:06d}"},
        )
        data = data_of(response, 201)
        return Victim(platform=self, case_id=data["case"]["id"], token=data["access_token"])

    def ready_case(
        self,
        *,
        account_number: str = ACCOUNT_NUMBER,
        transactions: tuple[tuple[str, int, str, str], ...] = LAN_VECTOR,
        only_amounts: set[int] | None = None,
    ) -> Victim:
        victim = self.create_case()
        image = png_bytes(f"case-{self.counter}".encode())
        self.vision.script(image, vision_payload(transactions=transactions, account_number=account_number))
        assert victim.upload(image).status_code == 201
        assert victim.process().status_code == 200
        response = victim.finish(only_amounts=only_amounts)
        assert response.status_code == 200, response.text
        return victim

    def staff(self, method: str, path: str, *, token: str = STAFF_TOKEN, **kwargs: Any) -> Response:
        headers = {"Authorization": f"Bearer {token}", **kwargs.pop("headers", {})}
        return self.client.request(method, f"{API_PREFIX}{path}", headers=headers, **kwargs)

    def check_account(self, account_number: str = ACCOUNT_NUMBER, bank_code: str = BANK_CODE) -> Response:
        return self.client.post(
            f"{API_PREFIX}/risk-checks/accounts",
            json={"account_number": account_number, "bank_code": bank_code},
            headers=PARTNER_HEADERS,
        )

    def component_of(self, victim: Victim) -> dict[str, Any]:
        return data_of(self.staff("GET", f"/console/cases/{victim.case_id}/component"))

    def recipient_entity_id(self, victim: Victim) -> str:
        entities = self.component_of(victim)["entities"]
        recipients = [item for item in entities if "recipient" in item["roles"] and item["entity_type"] == "bank_account"]
        assert recipients, entities
        return str(recipients[0]["entity_id"])

    def create_flag(
        self,
        victim: Victim,
        *,
        key: str = "flag-key-0001",
        reasons: list[str] | None = None,
    ) -> dict[str, Any]:
        component = self.component_of(victim)
        response = self.staff(
            "POST",
            "/console/risk-flags",
            headers={"Idempotency-Key": key},
            json={
                "entity_id": self.recipient_entity_id(victim),
                "risk_level": "high",
                "reason_codes": reasons or REASON_CODES,
                "expires_at": None,
                "component_version": component["component_version"],
            },
        )
        return dict(data_of(response, 201))

    def decide_flag(self, flag: dict[str, Any], action: str, **body: Any) -> Response:
        payload = {"review_note": "Đã đối chiếu các vụ đã xác nhận."} if action == "approve" else {"reason": "Lý do xử lý."}
        return self.staff(
            "POST",
            f"/console/risk-flags/{flag['flag_id']}/{action}",
            headers={"If-Match": flag["etag"]},
            json={**payload, **body},
        )

    def approve_flag(self, flag: dict[str, Any]) -> dict[str, Any]:
        return dict(data_of(self.decide_flag(flag, "approve")))

    def two_reporter_flag(self) -> tuple[Victim, Victim, dict[str, Any]]:
        first = self.ready_case()
        second = self.ready_case()
        return first, second, self.create_flag(first)

    def storage_objects(self) -> dict[str, bytes]:
        return self.casework.storage.objects


def _build_settings_for_acceptance(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "cors_allowed_origins": [ALLOWED_ORIGIN],
        "storage_local_root": tmp_path,
        "public_rate_limit_burst": 500,
        "public_rate_limit_per_minute": 500,
        "partner_rate_limit_burst": 500,
        "partner_rate_limit_per_minute": 500,
        "staff_credentials": [
            {"key_id": "staff-demo", "secret": STAFF_TOKEN, "scopes": ["console:read", "risk:review", "appeal:review"]},
            {"key_id": "staff-readonly", "secret": STAFF_READ_ONLY_TOKEN, "scopes": ["console:read"]},
            {"key_id": "staff-risk", "secret": RISK_ONLY_TOKEN, "scopes": ["console:read", "risk:review"]},
            {"key_id": "staff-appeal", "secret": APPEAL_ONLY_TOKEN, "scopes": ["appeal:review"]},
        ],
        "mcp_credentials": [{"key_id": "mcp-demo", "secret": MCP_KEY, "scopes": ["mcp:check"]}],
        "mcp_client_key": MCP_KEY,
    }
    values.update(overrides)
    return build_settings(**values)


def build_platform(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> Platform:
    monkeypatch.setattr("app.features.casework.infrastructure.tokens.get_settings", lambda: settings)
    world = build_casework_world()
    vision = ScriptedVision()
    runtime = replace(
        world.runtime,
        vision=vision,
        fingerprint=entity_fingerprint,
        tokens=HmacTokenIssuer(),
    )
    registry_store = RegistryStore(world.clock)
    registry_runtime = RegistryRuntime(
        transaction=RegistryScope(registry_store),
        support=CaseworkSupportGateway(),
        fingerprint=entity_fingerprint,
        now=world.clock,
    )

    @asynccontextmanager
    async def casework_standalone() -> AsyncIterator[CaseworkRuntime]:
        yield runtime

    @asynccontextmanager
    async def registry_standalone() -> AsyncIterator[RegistryRuntime]:
        yield registry_runtime

    monkeypatch.setattr("app.features.casework.application.facade.standalone_runtime", casework_standalone)
    monkeypatch.setattr("app.features.risk_registry.application.facade.standalone_runtime", registry_standalone)
    application = create_app()
    application.dependency_overrides[casework_runtime_dependency] = lambda: runtime
    application.dependency_overrides[registry_runtime_dependency] = lambda: registry_runtime
    client = TestClient(application, raise_server_exceptions=False)
    return Platform(
        app=application,
        client=client,
        casework=world,
        runtime=runtime,
        registry_store=registry_store,
        registry_runtime=registry_runtime,
        vision=vision,
        settings=settings,
    )


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Platform]:
    settings = _build_settings_for_acceptance(tmp_path)
    for _ in install_settings(monkeypatch, settings):
        yield build_platform(monkeypatch, settings)


@pytest.fixture
def limited_stack(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Platform]:
    settings = _build_settings_for_acceptance(
        tmp_path,
        public_rate_limit_burst=2,
        public_rate_limit_per_minute=1,
        partner_rate_limit_burst=2,
        partner_rate_limit_per_minute=1,
    )
    for _ in install_settings(monkeypatch, settings):
        yield build_platform(monkeypatch, settings)
