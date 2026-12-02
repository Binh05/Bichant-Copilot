import asyncio
import logging
import os
import re
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exception_handlers import register_exception_handlers
from app.core.exceptions import AppException, ErrorCode
from app.core.request_id import RequestIdMiddleware
from app.core.security import sign_token
from app.platform.storage.base import (
    MAX_OBJECT_BYTES,
    MAX_SIGNED_TTL_SECONDS,
    new_storage_key,
    validate_storage_key,
)
from app.platform.storage.delivery import router as delivery_router
from app.platform.storage.local import (
    FILE_ACCESS_PURPOSE,
    LocalFileStorage,
    get_file_storage,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"payload"
KEY_PATTERN = re.compile(r"^evidence/[0-9a-f]{32}\.png$")


def storage_for(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path / "root")


def test_put_creates_random_key_inside_root_and_reads_back(tmp_path: Path) -> None:
    storage = storage_for(tmp_path)
    first = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    second = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    assert KEY_PATTERN.fullmatch(first)
    assert first != second
    assert asyncio.run(storage.read(first)) == PNG_BYTES
    stored = (tmp_path / "root" / first).resolve()
    stored.relative_to((tmp_path / "root").resolve())
    leftovers = [path for path in (tmp_path / "root").rglob("*") if path.name.endswith(".tmp")]
    assert leftovers == []


def test_delete_removes_object_and_is_idempotent(tmp_path: Path) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    asyncio.run(storage.delete(key))
    asyncio.run(storage.delete(key))
    assert not (tmp_path / "root" / key).exists()
    with pytest.raises(AppException) as captured:
        asyncio.run(storage.read(key))
    assert captured.value.code == ErrorCode.STORAGE_UNAVAILABLE


@pytest.mark.parametrize(
    "key",
    [
        "../outside.png",
        "evidence/../../outside.png",
        "evidence/" + "a" * 32 + ".png/../x.png",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "evidence\\" + "a" * 32 + ".png",
        "evidence/" + "A" * 32 + ".png",
        "evidence/" + "a" * 31 + ".png",
        "evidence/" + "a" * 32 + ".exe",
        "Evidence/" + "a" * 32 + ".png",
        "",
    ],
)
def test_traversal_and_malformed_keys_are_rejected_everywhere(tmp_path: Path, key: str) -> None:
    storage = storage_for(tmp_path)
    with pytest.raises(ValueError):
        validate_storage_key(key)
    with pytest.raises(ValueError):
        asyncio.run(storage.read(key))
    with pytest.raises(ValueError):
        asyncio.run(storage.delete(key))
    with pytest.raises(ValueError):
        storage.signed_access(key)


@pytest.mark.parametrize("prefix", ["../evil", "a/b", "", "UPPER", "x" * 40, "with space"])
def test_put_rejects_unsafe_prefix_and_extension(tmp_path: Path, prefix: str) -> None:
    storage = storage_for(tmp_path)
    with pytest.raises(ValueError):
        asyncio.run(storage.put(prefix, PNG_BYTES, "png"))
    with pytest.raises(ValueError):
        new_storage_key("evidence", "exe")
    assert not (tmp_path / "root").exists()


def test_put_failure_maps_to_storage_unavailable_and_cleans_temporary_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = storage_for(tmp_path)

    def failing_replace(source: object, destination: object) -> None:
        raise OSError(r"C:\secret\path\disk full")

    monkeypatch.setattr(os, "replace", failing_replace)
    with pytest.raises(AppException) as captured:
        asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    assert captured.value.code == ErrorCode.STORAGE_UNAVAILABLE
    assert captured.value.status_code == 503
    assert "secret" not in captured.value.message
    assert [path for path in (tmp_path / "root").rglob("*") if path.is_file()] == []


def test_delete_failure_maps_to_storage_delete_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))

    def failing_unlink(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError("locked by another process")

    monkeypatch.setattr(Path, "unlink", failing_unlink)
    with pytest.raises(AppException) as captured:
        asyncio.run(storage.delete(key))
    assert captured.value.code == ErrorCode.STORAGE_DELETE_FAILED
    assert captured.value.status_code == 503
    assert "locked" not in captured.value.message


def test_oversized_object_is_rejected_before_touching_disk(tmp_path: Path) -> None:
    storage = storage_for(tmp_path)
    with pytest.raises(AppException) as captured:
        asyncio.run(storage.put("evidence", bytes(MAX_OBJECT_BYTES + 1), "png"))
    assert captured.value.code == ErrorCode.FILE_TOO_LARGE
    assert not (tmp_path / "root").exists()


def test_storage_never_logs_keys_or_urls(
    tmp_path: Path,
    foundation_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    storage = storage_for(tmp_path)
    with caplog.at_level(logging.DEBUG):
        key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
        asyncio.run(storage.read(key))
        storage.signed_access(key)
        asyncio.run(storage.delete(key))
    assert key not in caplog.text
    assert "/files/" not in caplog.text


def test_signed_access_ttl_is_capped_and_sanitizes_download_name(
    tmp_path: Path,
    foundation_settings: Settings,
) -> None:
    storage = LocalFileStorage(tmp_path / "root", "https://api.example.test/")
    key = new_storage_key("document", "pdf")
    long_lived = storage.signed_access(key, ttl_seconds=86400, download_name="../báo cáo.pdf")
    short_lived = storage.signed_access(key, ttl_seconds=0)
    assert long_lived.expires_in_seconds == MAX_SIGNED_TTL_SECONDS
    assert short_lived.expires_in_seconds == 1
    assert long_lived.url.startswith("https://api.example.test/api/v1/files/")
    assert ".." not in long_lived.url.split("/files/")[1]


def test_deliver_round_trip_rejects_tampered_and_expired_tokens(
    tmp_path: Path,
    foundation_settings: Settings,
) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    token = storage.signed_access(key, download_name="../my file.png").url.rsplit("/", 1)[1]
    delivered = asyncio.run(storage.deliver(token))
    assert delivered.content == PNG_BYTES
    assert delivered.content_type == "image/png"
    assert delivered.download_name == "_my_file.png"

    tampered = token[:-3] + ("AAA" if not token.endswith("AAA") else "BBB")
    expired = sign_token(FILE_ACCESS_PURPOSE, {"k": key, "n": None}, ttl_seconds=1, now=time.time() - 60)
    traversal = sign_token(FILE_ACCESS_PURPOSE, {"k": "../../x.png", "n": None}, ttl_seconds=60)
    for bad in (tampered, expired, "garbage", sign_token("other", {"k": key}, ttl_seconds=60)):
        with pytest.raises(AppException) as captured:
            asyncio.run(storage.deliver(bad))
        assert captured.value.code == ErrorCode.RESOURCE_NOT_FOUND
    with pytest.raises(ValueError):
        asyncio.run(storage.deliver(traversal))


def test_delivery_route_serves_file_and_maps_errors_to_envelope(
    tmp_path: Path,
    foundation_settings: Settings,
) -> None:
    storage = storage_for(tmp_path)
    key = asyncio.run(storage.put("evidence", PNG_BYTES, "png"))
    token = storage.signed_access(key, download_name="chung-cu.png").url.rsplit("/", 1)[1]
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    app.include_router(delivery_router, prefix="/api/v1")
    app.dependency_overrides[get_file_storage] = lambda: storage
    register_exception_handlers(app)
    client = TestClient(app)

    ok = client.get(f"/api/v1/files/{token}")
    assert ok.status_code == 200
    assert ok.content == PNG_BYTES
    assert ok.headers["content-type"] == "image/png"
    assert ok.headers["content-disposition"] == 'inline; filename="chung-cu.png"'
    assert "sandbox" in ok.headers["content-security-policy"]

    bad = client.get("/api/v1/files/not-a-token")
    assert bad.status_code == 404
    assert bad.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
    assert set(bad.json()) == {"success", "data", "error", "meta"}

    asyncio.run(storage.delete(key))
    gone = client.get(f"/api/v1/files/{token}")
    assert gone.status_code == 503
    assert gone.json()["error"]["code"] == "STORAGE_UNAVAILABLE"
    assert str(tmp_path) not in gone.text