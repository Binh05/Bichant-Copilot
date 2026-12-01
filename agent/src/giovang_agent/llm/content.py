"""Tạo khối nội dung cho Converse.

Dạng khối theo AWS Bedrock API Reference: `ContentBlock`, `ImageBlock`, `ImageSource`,
`CachePointBlock`, `ToolResultBlock`.
"""

from collections.abc import Iterable
from typing import Any, Literal

from ..schemas import MAX_IMAGE_BYTES
from .client import Block, Message

ImageFormat = Literal["png", "jpeg"]

_MIME_FORMATS: dict[str, ImageFormat] = {"image/png": "png", "image/jpeg": "jpeg", "image/jpg": "jpeg"}
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


def text(value: str) -> Block:
    if not value:
        raise ValueError("khối text không được rỗng")
    return {"text": value}


def sniff_image_format(data: bytes) -> ImageFormat | None:
    if data.startswith(_PNG_MAGIC):
        return "png"
    if data.startswith(_JPEG_MAGIC):
        return "jpeg"
    return None


def image(data: bytes, format: ImageFormat | None = None) -> Block:
    """Khối ảnh từ bytes. Định dạng tự nhận theo chữ ký file; nếu truyền thì phải khớp."""
    if not data:
        raise ValueError("ảnh rỗng")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"ảnh quá {MAX_IMAGE_BYTES} bytes")
    sniffed = sniff_image_format(data)
    if sniffed is None:
        raise ValueError("chỉ nhận ảnh png hoặc jpeg")
    if format is not None and format != sniffed:
        raise ValueError(f"định dạng {format} không khớp nội dung ảnh ({sniffed})")
    return {"image": {"format": sniffed, "source": {"bytes": data}}}


def image_from_mime(data: bytes, mime: str) -> Block:
    """Như `image`, nhận `Evidence.mime` (ví dụ "image/png")."""
    fmt = _MIME_FORMATS.get(mime.lower())
    if fmt is None:
        raise ValueError(f"mime ảnh không hỗ trợ: {mime}")
    return image(data, fmt)


def cache_point(ttl: Literal["5m", "1h"] | None = None) -> Block:
    """Điểm cache prompt. Chỉ truyền `ttl` khi model hỗ trợ, không thì Bedrock trả ValidationException."""
    point: dict[str, str] = {"type": "default"}
    if ttl is not None:
        point["ttl"] = ttl
    return {"cachePoint": point}


def is_cache_point(block: Block) -> bool:
    return "cachePoint" in block


def strip_cache_points(blocks: Iterable[Block]) -> list[Block]:
    return [b for b in blocks if not is_cache_point(b)]


def strip_cache_points_from_messages(messages: Iterable[Message]) -> list[Message]:
    return [{**m, "content": strip_cache_points(m.get("content") or [])} for m in messages]


def _blocks(parts: tuple[str | Block, ...]) -> list[Block]:
    if not parts:
        raise ValueError("lượt hội thoại phải có ít nhất một khối")
    return [text(p) if isinstance(p, str) else p for p in parts]


def user(*parts: str | Block) -> Message:
    """`user("Đọc các ảnh sau", image(a), image(b))`. Chuỗi được đổi thành khối text."""
    return {"role": "user", "content": _blocks(parts)}


def assistant(*parts: str | Block) -> Message:
    return {"role": "assistant", "content": _blocks(parts)}


def system(*parts: str | Block) -> list[Block]:
    """Danh sách khối system, ví dụ `system(PROMPT, cache_point())`."""
    return _blocks(parts)


def tool_result(
    tool_use_id: str,
    content: str | dict[str, Any],
    *,
    status: Literal["success", "error"] | None = None,
) -> Block:
    """Khối `toolResult`: chuỗi thành khối text, dict thành khối json.

    `status` chỉ được Claude và Nova hỗ trợ (theo tài liệu AWS).
    """
    inner: list[Block] = [{"text": content}] if isinstance(content, str) else [{"json": content}]
    result: dict[str, Any] = {"toolUseId": tool_use_id, "content": inner}
    if status is not None:
        result["status"] = status
    return {"toolResult": result}


def neutralize_tags(untrusted: str) -> str:
    """Đổi `<` `>` trong văn bản không tin cậy thành dấu trông giống nhưng không phải thẻ.

    Prompt bọc văn bản người dùng dán vào trong một thẻ; văn bản không được tự đóng thẻ đó,
    kể cả bằng cách lồng (`</van_</van_ban>ban>`) hay đổi hoa thường.
    """
    return untrusted.replace("<", "\u2039").replace(">", "\u203a")
