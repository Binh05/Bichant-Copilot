import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol

MAX_SIGNED_TTL_SECONDS: Final = 300
MAX_OBJECT_BYTES: Final = 25 * 1024 * 1024

CONTENT_TYPES: Final = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "pdf": "application/pdf",
}

_PREFIX_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_KEY_PATTERN = re.compile(r"^(?P<prefix>[a-z][a-z0-9_]{0,31})/[0-9a-f]{32}\.(?P<extension>[a-z0-9]{1,8})$")


@dataclass(frozen=True, slots=True)
class SignedAccess:
    url: str
    expires_at: datetime
    expires_in_seconds: int


class FileStorage(Protocol):
    async def put(self, prefix: str, data: bytes, extension: str) -> str: ...

    async def read(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...

    def signed_access(
        self,
        key: str,
        ttl_seconds: int = MAX_SIGNED_TTL_SECONDS,
        download_name: str | None = None,
    ) -> SignedAccess: ...


def new_storage_key(prefix: str, extension: str) -> str:
    if not _PREFIX_PATTERN.fullmatch(prefix) or extension not in CONTENT_TYPES:
        raise ValueError("Unsupported storage prefix or extension")
    return f"{prefix}/{secrets.token_hex(16)}.{extension}"


def validate_storage_key(key: str) -> str:
    match = _KEY_PATTERN.fullmatch(key)
    if match is None or match["extension"] not in CONTENT_TYPES:
        raise ValueError("Invalid storage key")
    return key


def content_type_for_key(key: str) -> str:
    return CONTENT_TYPES[validate_storage_key(key).rsplit(".", 1)[1]]
