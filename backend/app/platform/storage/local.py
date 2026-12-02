import asyncio
import contextlib
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings
from app.core.exceptions import AppException, ErrorCode
from app.core.security import sign_token, verify_token
from app.platform.storage.base import (
    MAX_OBJECT_BYTES,
    MAX_SIGNED_TTL_SECONDS,
    SignedAccess,
    content_type_for_key,
    new_storage_key,
    validate_storage_key,
)

FILE_DELIVERY_PATH = "/api/v1/files"
FILE_ACCESS_PURPOSE = "file-access"

_DOWNLOAD_NAME_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_ENFORCE_POSIX_PERMISSIONS = os.name == "posix"
_PRIVATE_DIRECTORY_MODE = 0o700
_PRIVATE_FILE_MODE = 0o600
_GROUP_AND_OTHER_BITS = 0o077
_NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW | _BINARY
_READ_FLAGS = os.O_RDONLY | _NO_FOLLOW | _BINARY


@dataclass(frozen=True, slots=True)
class DeliveredFile:
    content: bytes
    content_type: str
    download_name: str | None


def is_private_mode(info: os.stat_result) -> bool:
    return stat.S_IMODE(info.st_mode) & _GROUP_AND_OTHER_BITS == 0


def is_owned_directory(info: os.stat_result, owner_id: int) -> bool:
    return stat.S_ISDIR(info.st_mode) and info.st_uid == owner_id


def is_private_file(info: os.stat_result, owner_id: int) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_uid == owner_id and is_private_mode(info)


def _safe_download_name(name: str | None) -> str | None:
    if not name:
        return None
    cleaned = _DOWNLOAD_NAME_UNSAFE.sub("_", name)[:100].lstrip(".")
    return cleaned or None


class LocalFileStorage:
    def __init__(self, root: Path, public_base_url: str | None = None) -> None:
        self._root = root.resolve()
        self._public_base_url = public_base_url.rstrip("/") if public_base_url else ""

    def _resolve(self, key: str) -> Path:
        return self._root / validate_storage_key(key)

    async def put(self, prefix: str, data: bytes, extension: str) -> str:
        if len(data) > MAX_OBJECT_BYTES:
            raise AppException(code=ErrorCode.FILE_TOO_LARGE)
        key = new_storage_key(prefix, extension)
        await asyncio.to_thread(self._write, self._resolve(key), data)
        return key

    def _write(self, path: Path, data: bytes) -> None:
        temporary = path.with_name(f".{path.name}.tmp")
        try:
            self._ensure_private_directory(self._root, parents=True)
            self._ensure_private_directory(path.parent, parents=False)
            descriptor = os.open(temporary, _CREATE_FLAGS, _PRIVATE_FILE_MODE)
            with os.fdopen(descriptor, "wb") as handle:
                if _ENFORCE_POSIX_PERMISSIONS:
                    os.fchmod(handle.fileno(), _PRIVATE_FILE_MODE)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except OSError as exc:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise AppException(code=ErrorCode.STORAGE_UNAVAILABLE) from exc

    def _ensure_private_directory(self, directory: Path, parents: bool) -> None:
        directory.mkdir(mode=_PRIVATE_DIRECTORY_MODE, parents=parents, exist_ok=True)
        if not _ENFORCE_POSIX_PERMISSIONS:
            return
        owner_id = os.geteuid()
        info = os.lstat(directory)
        if not is_owned_directory(info, owner_id):
            raise PermissionError("Storage directory is not owned by the service user")
        if not is_private_mode(info):
            os.chmod(directory, _PRIVATE_DIRECTORY_MODE)
            if not is_private_mode(os.lstat(directory)):
                raise PermissionError("Storage directory permissions are not private")

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._read, self._resolve(key))

    def _read(self, path: Path) -> bytes:
        try:
            if _ENFORCE_POSIX_PERMISSIONS:
                self._require_private_directory(self._root)
                self._require_private_directory(path.parent)
            descriptor = os.open(path, _READ_FLAGS)
            with os.fdopen(descriptor, "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise PermissionError("Storage object is not a regular file")
                if _ENFORCE_POSIX_PERMISSIONS and not is_private_file(info, os.geteuid()):
                    raise PermissionError("Storage object permissions are not private")
                if info.st_size > MAX_OBJECT_BYTES:
                    raise AppException(code=ErrorCode.FILE_TOO_LARGE)
                return handle.read()
        except OSError as exc:
            raise AppException(code=ErrorCode.STORAGE_UNAVAILABLE) from exc

    def _require_private_directory(self, directory: Path) -> None:
        info = os.lstat(directory)
        if not is_owned_directory(info, os.geteuid()) or not is_private_mode(info):
            raise PermissionError("Storage directory is not private")

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._delete, self._resolve(key))

    def _delete(self, path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise AppException(code=ErrorCode.STORAGE_DELETE_FAILED) from exc

    def signed_access(
        self,
        key: str,
        ttl_seconds: int = MAX_SIGNED_TTL_SECONDS,
        download_name: str | None = None,
    ) -> SignedAccess:
        validate_storage_key(key)
        ttl = min(max(ttl_seconds, 1), MAX_SIGNED_TTL_SECONDS)
        token = sign_token(
            FILE_ACCESS_PURPOSE,
            {"k": key, "n": _safe_download_name(download_name)},
            ttl_seconds=ttl,
        )
        return SignedAccess(
            url=f"{self._public_base_url}{FILE_DELIVERY_PATH}/{token}",
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
            expires_in_seconds=ttl,
        )

    async def deliver(self, token: str) -> DeliveredFile:
        claims = verify_token(FILE_ACCESS_PURPOSE, token)
        if claims is None or not isinstance(claims.get("k"), str):
            raise AppException(code=ErrorCode.RESOURCE_NOT_FOUND)
        key = claims["k"]
        name = claims.get("n")
        return DeliveredFile(
            content=await self.read(key),
            content_type=content_type_for_key(key),
            download_name=name if isinstance(name, str) else None,
        )


@lru_cache
def get_file_storage() -> LocalFileStorage:
    current = get_settings()
    root = current.storage_local_root or Path(tempfile.gettempdir()) / "gio-vang-storage"
    return LocalFileStorage(root, current.storage_public_base_url)
