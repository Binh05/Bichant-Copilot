import hashlib
import re
import unicodedata
from dataclasses import dataclass

from app.features.casework.domain.errors import InvalidImage, InvalidValue
from app.features.casework.domain.jpeg import JPEG_SIGNATURE, parse_jpeg
from app.features.casework.domain.png import PNG_SIGNATURE, parse_png
from app.features.casework.domain.states import MAX_FILENAME_LENGTH, MAX_IMAGE_BYTES

_UNSAFE_FILENAME = re.compile(r"[\\/]")


@dataclass(frozen=True, slots=True)
class ImageInfo:
    mime_type: str
    extension: str
    width: int
    height: int
    sha256: bytes


def sanitize_filename(filename: str | None) -> str | None:
    if filename is None:
        return None
    base = _UNSAFE_FILENAME.split(unicodedata.normalize("NFC", filename))[-1]
    cleaned = "".join(
        character for character in base if unicodedata.category(character) not in {"Cc", "Cf", "Cs", "Co", "Cn"}
    ).strip()
    if len(cleaned) > MAX_FILENAME_LENGTH:
        raise InvalidValue("FILENAME_TOO_LONG")
    return cleaned or None


def inspect_image(data: bytes) -> ImageInfo:
    if len(data) > MAX_IMAGE_BYTES:
        raise InvalidImage("too_large")
    if data.startswith(PNG_SIGNATURE):
        mime_type, extension = "image/png", "png"
        width, height = parse_png(data)
    elif data.startswith(JPEG_SIGNATURE):
        mime_type, extension = "image/jpeg", "jpg"
        width, height = parse_jpeg(data)
    else:
        raise InvalidImage("unsupported")
    return ImageInfo(
        mime_type=mime_type,
        extension=extension,
        width=width,
        height=height,
        sha256=hashlib.sha256(data).digest(),
    )
