import json
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response

from app.core.exception_handlers import register_exception_handlers
from app.core.http_headers import SecurityHeadersMiddleware
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.core.request_id import RequestIdMiddleware
from app.features.casework.application.runtime import Runtime
from app.features.casework.tests.fakes import World, build_world
from app.features.casework.tests.images import jpeg_bytes, png_bytes
from app.features.casework.web.dependencies import get_runtime
from app.features.casework.web.router import router
from app.platform.llm.schemas import VisionExtraction

__all__ = ["jpeg_bytes", "png_bytes"]
API_PREFIX = "/api/v1"
ENVELOPE_KEYS = {"success", "data", "error", "meta"}
CONSENT = {"accepted": True, "version": "2026-11-29"}
ACCOUNT = {"account_number": "970412345678", "bank_code": "VCB"}
LAN_VECTOR = (
    ("outgoing", 200_000, "2026-11-29T14:05:00+07:00", "FT0001"),
    ("incoming", 260_000, "2026-11-29T14:12:00+07:00", "FT0002"),
    ("outgoing", 1_500_000, "2026-11-29T14:20:00+07:00", "FT0003"),
    ("outgoing", 5_000_000, "2026-11-29T14:48:00+07:00", "FT0004"),
)


def vision_output(
    *,
    transactions: tuple[tuple[str, int, str, str], ...] = LAN_VECTOR,
    fields: bool = True,
    bank_name: str | None = "Vietcombank",
    account: dict[str, str] | None = None,
) -> VisionExtraction:
    payload: dict[str, Any] = {
        "fields": [],
        "transactions": [
            {
                "direction": direction,
                "amount_vnd": amount,
                "occurred_at": occurred_at,
                "transaction_code": code,
                "bank_name": bank_name,
                "counterparty_name": "NGUYEN VAN B",
                "counterparty_account": account or ACCOUNT,
                "confidence": 0.9,
            }
            for direction, amount, occurred_at, code in transactions
        ],
    }
    if fields:
        payload["fields"] = [
            {"field_key": "victim.full_name", "value": "Nguyen Thi Lan", "confidence": 0.9},
            {"field_key": "victim.phone", "value": "0912 345 678", "confidence": 0.8},
            {"field_key": "incident.summary", "value": "Bi yeu cau nop phi rut tien", "confidence": 0.7},
        ]
    return VisionExtraction.model_validate(json.loads(json.dumps(payload)))


def build_app(runtime: Runtime) -> FastAPI:
    application = FastAPI()
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(RequestIdMiddleware)
    application.include_router(router, prefix=API_PREFIX)
    register_exception_handlers(application)
    application.dependency_overrides[get_runtime] = lambda: runtime
    limiter = RateLimiter()
    application.dependency_overrides[get_rate_limiter] = lambda: limiter
    return application


def assert_envelope(response: Response) -> dict[str, Any]:
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert set(body) == ENVELOPE_KEYS
    assert body["meta"]["request_id"] == response.headers["X-Request-ID"]
    if body["success"]:
        assert body["error"] is None
    else:
        assert body["data"] is None
        assert set(body["error"]) == {"code", "message", "details"}
    return body


def error_code(response: Response) -> str:
    body = assert_envelope(response)
    assert body["success"] is False
    return str(body["error"]["code"])


@dataclass
class CaseClient:
    client: TestClient
    case_id: str
    token: str
    world: World
    counter: int = 0

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def path(self, suffix: str = "") -> str:
        return f"{API_PREFIX}/cases/{self.case_id}{suffix}"

    def call(self, method: str, suffix: str = "", *, key: str | None = None, **kwargs: Any) -> Response:
        headers = {**self.headers, **kwargs.pop("headers", {})}
        if key is not None:
            headers["Idempotency-Key"] = key
        return self.client.request(method, self.path(suffix), headers=headers, **kwargs)

    def upload(self, *images: bytes, names: tuple[str, ...] | None = None) -> Response:
        files = [
            ("files", ((names[index] if names else f"shot-{index}.png"), data, "image/png"))
            for index, data in enumerate(images)
        ]
        return self.call("POST", "/evidence/images", files=files)

    def process(self, key: str = "process-key-0001") -> Response:
        return self.call("POST", "/processing", key=key)

    def review(self) -> dict[str, Any]:
        response = self.call("GET", "/review")
        assert response.status_code == 200
        return dict(assert_envelope(response)["data"])

    def confirm_field(self, field: dict[str, Any], value: Any = None, *, with_value: bool = False) -> Response:
        payload: dict[str, Any] = {"action": "confirm"}
        if with_value:
            payload["confirmed_value"] = value
        return self.call("PATCH", f"/fields/{field['id']}", json=payload, headers={"If-Match": f'"{field["version"]}"'})

    def confirm_transaction(self, transaction: dict[str, Any], **changes: Any) -> Response:
        return self.call(
            "PATCH",
            f"/transactions/{transaction['id']}",
            json={"confirm": True, **changes},
            headers={"If-Match": f'"{transaction["version"]}"'},
        )

    def field(self, key: str) -> dict[str, Any]:
        matches = [item for item in self.review()["fields"] if item["field_key"] == key and item["status"] != "rejected"]
        assert matches, key
        return dict(matches[0])

    def reach_ready(self) -> None:
        assert self.upload(png_bytes(b"ready")).status_code == 201
        assert self.process().status_code == 200
        for key in ("victim.full_name", "victim.phone", "recipient.account_number"):
            response = self.confirm_field(self.field(key))
            assert response.status_code == 200, response.text
        for transaction in self.review()["transactions"]:
            assert self.confirm_transaction(transaction).status_code == 200
        response = self.call("POST", "/confirm")
        assert response.status_code == 200, response.text


def create_case(client: TestClient, world: World, key: str = "create-key-0001", role: str = "victim") -> CaseClient:
    response = client.post(
        f"{API_PREFIX}/cases",
        json={"reporter_role": role, "helper_info": None, "consent": CONSENT},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    data = assert_envelope(response)["data"]
    return CaseClient(client=client, case_id=data["case"]["id"], token=data["access_token"], world=world)


def build_client(world: World | None = None, **vision: Any) -> tuple[TestClient, World]:
    current = world or build_world(vision_output(**vision))
    return TestClient(build_app(current.runtime), raise_server_exceptions=False), current


def ready_case(*, bank_names: bool = True) -> CaseClient:
    client, world = build_client()
    case = create_case(client, world)
    case.upload(png_bytes(b"doc"))
    case.process()
    for key in ("victim.full_name", "victim.phone", "recipient.account_number", "incident.summary"):
        assert case.confirm_field(case.field(key)).status_code == 200
    for transaction in case.review()["transactions"]:
        if transaction["amount_vnd"] == 5_000_000:
            continue
        bank = "Vietcombank" if bank_names else None
        assert case.confirm_transaction(transaction, bank_name=bank).status_code == 200
    assert case.call("POST", "/confirm").status_code == 200
    return case


def request_documents(case: CaseClient, types: list[str], key: str = "documents-key-0001") -> Response:
    return case.call("POST", "/documents", key=key, json={"document_types": types})