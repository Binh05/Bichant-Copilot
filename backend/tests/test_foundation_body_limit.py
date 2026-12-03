import asyncio
import json
from typing import Annotated, Any

import pytest
from fastapi import Body, FastAPI, Request
from fastapi.testclient import TestClient

from app.core.exception_handlers import register_exception_handlers
from app.core.responses import ApiResponse, success_response
from app.main import (
    API_PREFIX,
    DEFAULT_BODY_LIMIT_BYTES,
    IMAGE_UPLOAD_BODY_LIMIT_BYTES,
    SCAM_CHECK_IMAGE_BODY_LIMIT_BYTES,
    TEXT_EVIDENCE_BODY_LIMIT_BYTES,
    create_app,
    install_edge_middleware,
)

ALLOWED_ORIGIN = "https://app.example.test"
CASE_ID = "0b7f4b5c-5d89-4d26-87bb-7df33c0633df"
TEXT_PATH = f"{API_PREFIX}/cases/{CASE_ID}/evidence/text"
IMAGE_PATH = f"{API_PREFIX}/cases/{CASE_ID}/evidence/images"
SCAM_IMAGE_PATH = f"{API_PREFIX}/scam-checks/image"
JSON_PATH = f"{API_PREFIX}/cases"
MEBIBYTE = 1024 * 1024


class Probe:
    def __init__(self) -> None:
        self.handler_calls = 0
        self.body_bytes = 0


def build_app(probe: Probe) -> FastAPI:
    app = FastAPI()

    @app.post("/boom")
    async def boom() -> ApiResponse[dict[str, str]]:
        raise RuntimeError("provider said account 970412345678")

    @app.post(JSON_PATH)
    async def json_route(request: Request, payload: Annotated[dict[str, Any], Body()]) -> ApiResponse[dict[str, int]]:
        probe.handler_calls += 1
        return success_response(request, {"keys": len(payload)})

    @app.post(TEXT_PATH)
    async def text_route(request: Request) -> ApiResponse[dict[str, int]]:
        probe.handler_calls += 1
        probe.body_bytes = len(await request.body())
        return success_response(request, {"size": probe.body_bytes})

    @app.post(IMAGE_PATH)
    async def image_route(request: Request) -> ApiResponse[dict[str, int]]:
        probe.handler_calls += 1
        async for chunk in request.stream():
            probe.body_bytes += len(chunk)
        return success_response(request, {"size": probe.body_bytes})

    register_exception_handlers(app)
    install_edge_middleware(app, [ALLOWED_ORIGIN])
    return app


@pytest.fixture
def probe() -> Probe:
    return Probe()


@pytest.fixture
def client(probe: Probe) -> TestClient:
    return TestClient(build_app(probe), raise_server_exceptions=False)


class AsgiResult:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.chunks_requested = 0

    @property
    def status(self) -> int:
        return next(m["status"] for m in self.messages if m["type"] == "http.response.start")

    @property
    def headers(self) -> dict[str, str]:
        start = next(m for m in self.messages if m["type"] == "http.response.start")
        return {name.decode().lower(): value.decode() for name, value in start["headers"]}

    @property
    def body(self) -> dict[str, Any]:
        raw = b"".join(m.get("body", b"") for m in self.messages if m["type"] == "http.response.body")
        return json.loads(raw)


def run_asgi(
    app: FastAPI,
    path: str,
    chunks: list[bytes],
    headers: list[tuple[bytes, bytes]] | None = None,
) -> AsgiResult:
    result = AsgiResult()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/octet-stream"), *(headers or [])],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
        "state": {},
    }
    pending = list(chunks)

    async def receive() -> dict[str, Any]:
        if not pending:
            return {"type": "http.disconnect"}
        result.chunks_requested += 1
        chunk = pending.pop(0)
        return {"type": "http.request", "body": chunk, "more_body": bool(pending)}

    async def send(message: dict[str, Any]) -> None:
        result.messages.append(message)

    asyncio.run(app(scope, receive, send))
    return result


def assert_shared_413(response_headers: dict[str, str], body: dict[str, Any]) -> None:
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "REQUEST_TOO_LARGE"
    assert body["error"]["details"] == []
    assert response_headers["x-request-id"] == body["meta"]["request_id"]
    assert response_headers["content-type"] == "application/json"
    assert response_headers["x-content-type-options"] == "nosniff"
    assert response_headers["cache-control"] == "no-store"
    assert response_headers["connection"] == "close"


def test_content_length_over_default_limit_is_rejected_before_the_handler(
    client: TestClient,
    probe: Probe,
) -> None:
    payload = json.dumps({"filler": "x" * DEFAULT_BODY_LIMIT_BYTES})
    response = client.post(JSON_PATH, content=payload, headers={"Content-Type": "application/json"})

    assert response.status_code == 413
    assert_shared_413({k.lower(): v for k, v in response.headers.items()}, response.json())
    assert probe.handler_calls == 0


def test_small_json_body_passes_through(client: TestClient, probe: Probe) -> None:
    response = client.post(JSON_PATH, json={"consent": True})

    assert response.status_code == 200
    assert response.json()["data"] == {"keys": 1}
    assert probe.handler_calls == 1


def test_rejection_carries_cors_headers_for_allowed_origin(client: TestClient) -> None:
    response = client.post(
        JSON_PATH,
        content=b"x" * (DEFAULT_BODY_LIMIT_BYTES + 1),
        headers={"Origin": ALLOWED_ORIGIN, "Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert response.headers["x-request-id"] == response.json()["meta"]["request_id"]


def test_client_supplied_request_id_is_echoed_on_rejection(client: TestClient) -> None:
    response = client.post(
        JSON_PATH,
        content=b"x" * (DEFAULT_BODY_LIMIT_BYTES + 1),
        headers={"X-Request-ID": "client-supplied-id-01", "Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.headers["x-request-id"] == "client-supplied-id-01"
    assert response.json()["meta"]["request_id"] == "client-supplied-id-01"


def test_streamed_body_without_content_length_is_cut_off_mid_stream(probe: Probe) -> None:
    app = build_app(probe)
    chunk = b"x" * (64 * 1024)
    chunks = [chunk] * 10

    result = run_asgi(app, JSON_PATH, chunks)

    assert result.status == 413
    assert_shared_413(result.headers, result.body)
    assert probe.handler_calls == 0
    assert result.chunks_requested <= 5
    assert [m["type"] for m in result.messages].count("http.response.start") == 1


def test_streamed_body_over_limit_never_reaches_the_json_handler(probe: Probe) -> None:
    app = build_app(probe)
    document = b'{"filler":"' + b"x" * DEFAULT_BODY_LIMIT_BYTES + b'"}'
    chunks = [document[i : i + 32768] for i in range(0, len(document), 32768)]

    result = run_asgi(app, JSON_PATH, chunks)

    assert result.status == 413
    assert probe.handler_calls == 0


def test_understated_content_length_cannot_bypass_streaming_limit(probe: Probe) -> None:
    app = build_app(probe)
    chunks = [b"x" * (64 * 1024)] * 8

    result = run_asgi(app, JSON_PATH, chunks, headers=[(b"content-length", b"100")])

    assert result.status == 413
    assert probe.handler_calls == 0


@pytest.mark.parametrize("value", [b"abc", b"-1", b"1.5", b" 12", b"9" * 40])
def test_malformed_content_length_is_a_shared_400(probe: Probe, value: bytes) -> None:
    result = run_asgi(build_app(probe), JSON_PATH, [b"{}"], headers=[(b"content-length", value)])

    assert result.status == 400
    assert result.body["error"]["code"] == "INVALID_REQUEST"
    assert result.headers["x-request-id"] == result.body["meta"]["request_id"]
    assert probe.handler_calls == 0


def test_duplicate_content_length_headers_are_rejected(probe: Probe) -> None:
    headers = [(b"content-length", b"2"), (b"content-length", b"2")]

    result = run_asgi(build_app(probe), JSON_PATH, [b"{}"], headers=headers)

    assert result.status == 400
    assert probe.handler_calls == 0


def test_text_evidence_route_allows_its_contract_size_and_rejects_beyond(
    client: TestClient,
    probe: Probe,
) -> None:
    allowed = client.post(TEXT_PATH, content=b"x" * (100 * 1024 + 4096))
    assert allowed.status_code == 200
    assert probe.body_bytes == 100 * 1024 + 4096

    rejected = client.post(TEXT_PATH, content=b"x" * (TEXT_EVIDENCE_BODY_LIMIT_BYTES + 1))
    assert rejected.status_code == 413
    assert rejected.json()["error"]["code"] == "REQUEST_TOO_LARGE"
    assert probe.handler_calls == 1


def test_limits_follow_the_documented_contract() -> None:
    assert DEFAULT_BODY_LIMIT_BYTES == 256 * 1024
    assert 100 * 1024 < TEXT_EVIDENCE_BODY_LIMIT_BYTES <= 110 * 1024
    assert TEXT_EVIDENCE_BODY_LIMIT_BYTES < DEFAULT_BODY_LIMIT_BYTES
    assert IMAGE_UPLOAD_BODY_LIMIT_BYTES >= 10 * 5 * MEBIBYTE + MEBIBYTE


def test_image_route_accepts_ten_maximum_images_by_streaming(probe: Probe) -> None:
    app = build_app(probe)
    total = 10 * 5 * MEBIBYTE + 512 * 1024
    chunk = b"\x00" * MEBIBYTE
    chunks = [chunk] * (total // MEBIBYTE) + [b"\x00" * (total % MEBIBYTE)]

    result = run_asgi(app, IMAGE_PATH, chunks)

    assert result.status == 200
    assert probe.body_bytes == total


def test_image_route_rejects_declared_size_over_limit_without_reading(probe: Probe) -> None:
    declared = str(IMAGE_UPLOAD_BODY_LIMIT_BYTES + 1).encode()

    result = run_asgi(build_app(probe), IMAGE_PATH, [b"x"], headers=[(b"content-length", declared)])

    assert result.status == 413
    assert_shared_413(result.headers, result.body)
    assert result.chunks_requested == 0
    assert probe.handler_calls == 0


def test_image_route_cuts_off_streams_over_limit_after_the_handler_started(probe: Probe) -> None:
    app = build_app(probe)
    chunk = b"\x00" * MEBIBYTE
    chunks = [chunk] * (IMAGE_UPLOAD_BODY_LIMIT_BYTES // MEBIBYTE + 3)

    result = run_asgi(app, IMAGE_PATH, chunks)

    assert result.status == 413
    assert_shared_413(result.headers, result.body)
    assert probe.body_bytes <= IMAGE_UPLOAD_BODY_LIMIT_BYTES
    assert result.chunks_requested <= IMAGE_UPLOAD_BODY_LIMIT_BYTES // MEBIBYTE + 1


def test_text_limit_does_not_apply_to_other_methods_or_paths(client: TestClient) -> None:
    response = client.post(f"{TEXT_PATH}/extra", content=b"x" * (TEXT_EVIDENCE_BODY_LIMIT_BYTES + 1))

    assert response.status_code in {404, 405}
    assert response.json()["error"]["code"] in {"RESOURCE_NOT_FOUND", "METHOD_NOT_ALLOWED"}


def test_unexpected_exception_response_carries_every_edge_header(client: TestClient) -> None:
    response = client.post("/boom", headers={"Origin": ALLOWED_ORIGIN})

    body = response.json()
    assert response.status_code == 500
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "970412345678" not in response.text
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert response.headers["x-request-id"] == body["meta"]["request_id"]
    assert response.headers["content-type"] == "application/json"


def test_request_id_header_is_not_duplicated(client: TestClient) -> None:
    response = client.post("/boom")

    assert len(response.headers.get_list("x-request-id")) == 1
    assert len(response.headers.get_list("cache-control")) == 1


def test_unknown_route_and_wrong_method_keep_edge_headers(client: TestClient) -> None:
    missing = client.get("/nowhere", headers={"Origin": ALLOWED_ORIGIN})
    wrong_method = client.get("/boom", headers={"Origin": ALLOWED_ORIGIN})

    for response in (missing, wrong_method):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
        assert response.headers["x-request-id"] == response.json()["meta"]["request_id"]
    assert missing.status_code == 404
    assert wrong_method.status_code == 405


def test_preflight_is_answered_with_edge_headers(client: TestClient) -> None:
    response = client.options(
        JSON_PATH,
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-request-id"]


def test_production_app_has_no_http_base_middleware_left() -> None:
    assert create_app().user_middleware == []


@pytest.mark.parametrize(
    ("path", "size"),
    [
        (f"{API_PREFIX}/scam-checks/message", DEFAULT_BODY_LIMIT_BYTES + 1),
        (SCAM_IMAGE_PATH, SCAM_CHECK_IMAGE_BODY_LIMIT_BYTES + 1),
        (TEXT_PATH, TEXT_EVIDENCE_BODY_LIMIT_BYTES + 1),
        (f"{API_PREFIX}/appeals", DEFAULT_BODY_LIMIT_BYTES + 1),
    ],
)
def test_production_routes_reject_oversized_bodies_before_auth_or_database(path: str, size: int) -> None:
    production = TestClient(create_app(), raise_server_exceptions=False)

    response = production.post(path, content=b"x" * size, headers={"Content-Type": "application/json"})

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"
    assert response.headers["x-request-id"] == response.json()["meta"]["request_id"]


def test_production_image_route_rejects_declared_oversize_without_credentials() -> None:
    declared = str(IMAGE_UPLOAD_BODY_LIMIT_BYTES + 1).encode()

    result = run_asgi(create_app(), IMAGE_PATH, [b"x"], headers=[(b"content-length", declared)])

    assert result.status == 413
    assert_shared_413(result.headers, result.body)
    assert result.chunks_requested == 0


def test_production_image_route_authenticates_before_consuming_the_stream() -> None:
    chunk = b"\x00" * MEBIBYTE
    chunks = [chunk] * (IMAGE_UPLOAD_BODY_LIMIT_BYTES // MEBIBYTE + 3)

    result = run_asgi(create_app(), IMAGE_PATH, chunks)

    assert result.status == 401
    assert result.body["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert result.chunks_requested == 0


def test_production_scam_image_route_rejects_declared_oversize_before_reading() -> None:
    declared = str(SCAM_CHECK_IMAGE_BODY_LIMIT_BYTES + 1).encode()

    result = run_asgi(create_app(), SCAM_IMAGE_PATH, [b"x"], headers=[(b"content-length", declared)])

    assert result.status == 413
    assert_shared_413(result.headers, result.body)
    assert result.chunks_requested == 0


def test_production_scam_image_route_lets_uploads_over_the_default_limit_reach_the_check() -> None:
    production = TestClient(create_app(), raise_server_exceptions=False)
    payload = b"not an image" + b"\x00" * DEFAULT_BODY_LIMIT_BYTES

    response = production.post(SCAM_IMAGE_PATH, files={"file": ("shot.png", payload, "image/png")})

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"


def test_production_scam_image_route_caps_the_file_itself_at_five_mebibytes() -> None:
    production = TestClient(create_app(), raise_server_exceptions=False)
    payload = b"\x89PNG\r\n\x1a\n" + b"\x00" * (5 * MEBIBYTE)

    response = production.post(SCAM_IMAGE_PATH, files={"file": ("shot.png", payload, "image/png")})

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
