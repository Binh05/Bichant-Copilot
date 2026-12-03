import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass

from app.features.casework.domain.errors import InvalidImage
from app.features.casework.domain.image_limits import require_dimensions

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_CHUNKS = 4096
MAX_CHUNK_LENGTH = 0x7FFFFFFF
INFLATE_STEP = 64 * 1024
MAX_FILTER_TYPE = 4
HEADER_LENGTH = 13
CHUNK_OVERHEAD = 12
MAX_PALETTE_ENTRIES = 256
ALLOWED_DEPTHS = {
    0: frozenset({1, 2, 4, 8, 16}),
    2: frozenset({8, 16}),
    3: frozenset({1, 2, 4, 8}),
    4: frozenset({8, 16}),
    6: frozenset({8, 16}),
}
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
PALETTE_FORBIDDEN = frozenset({0, 4})
PALETTE_REQUIRED = 3
SINGLE_PASS = ((0, 0, 1, 1),)
ADAM7_PASSES = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)


@dataclass(frozen=True, slots=True)
class PngHeader:
    width: int
    height: int
    depth: int
    color_type: int
    interlaced: bool


def _corrupt() -> InvalidImage:
    return InvalidImage("corrupt")


def _pass_extent(size: int, start: int, step: int) -> int:
    return 0 if size <= start else (size - start + step - 1) // step


def _row_lengths(header: PngHeader) -> Iterator[int]:
    bits_per_pixel = CHANNELS[header.color_type] * header.depth
    for x_start, y_start, x_step, y_step in ADAM7_PASSES if header.interlaced else SINGLE_PASS:
        columns = _pass_extent(header.width, x_start, x_step)
        rows = _pass_extent(header.height, y_start, y_step)
        if columns == 0 or rows == 0:
            continue
        length = 1 + (columns * bits_per_pixel + 7) // 8
        for _ in range(rows):
            yield length


class ScanlineBudget:
    def __init__(self, header: PngHeader) -> None:
        self._rows = _row_lengths(header)
        self._left = 0

    def consume(self, chunk: bytes) -> None:
        offset = 0
        size = len(chunk)
        while offset < size:
            if self._left == 0:
                row = next(self._rows, None)
                if row is None:
                    raise _corrupt()
                self._left = row
                if chunk[offset] > MAX_FILTER_TYPE:
                    raise _corrupt()
            taken = min(self._left, size - offset)
            self._left -= taken
            offset += taken

    def complete(self) -> bool:
        return self._left == 0 and next(self._rows, None) is None


def _chunks(view: memoryview, start: int) -> Iterator[tuple[bytes, memoryview, int]]:
    position = start
    total = len(view)
    for _ in range(MAX_CHUNKS):
        if position >= total:
            return
        if position + CHUNK_OVERHEAD > total:
            raise _corrupt()
        length = struct.unpack(">I", view[position : position + 4])[0]
        kind = bytes(view[position + 4 : position + 8])
        body_end = position + 8 + length
        if length > MAX_CHUNK_LENGTH or body_end + 4 > total:
            raise _corrupt()
        if not (len(kind) == 4 and kind.isalpha() and kind[2] & 0x20 == 0):
            raise _corrupt()
        body = view[position + 8 : body_end]
        expected_crc = struct.unpack(">I", view[body_end : body_end + 4])[0]
        if zlib.crc32(body, zlib.crc32(kind)) != expected_crc:
            raise _corrupt()
        position = body_end + 4
        yield kind, body, position
    raise _corrupt()


def _parse_header(body: memoryview) -> PngHeader:
    if len(body) != HEADER_LENGTH:
        raise _corrupt()
    width, height, depth, color_type, compression, filtering, interlace = struct.unpack(">IIBBBBB", body)
    if color_type not in ALLOWED_DEPTHS or depth not in ALLOWED_DEPTHS[color_type]:
        raise _corrupt()
    if compression != 0 or filtering != 0 or interlace not in (0, 1):
        raise _corrupt()
    if width > MAX_CHUNK_LENGTH or height > MAX_CHUNK_LENGTH:
        raise _corrupt()
    require_dimensions(width, height)
    return PngHeader(width, height, depth, color_type, interlace == 1)


def _check_palette(header: PngHeader, body: memoryview) -> None:
    if header.color_type in PALETTE_FORBIDDEN:
        raise _corrupt()
    entries, remainder = divmod(len(body), 3)
    limit = min(MAX_PALETTE_ENTRIES, 1 << header.depth)
    if remainder or entries < 1 or entries > limit:
        raise _corrupt()


class PngReader:
    def __init__(self) -> None:
        self._header: PngHeader | None = None
        self._budget: ScanlineBudget | None = None
        self._inflater = zlib.decompressobj()
        self._has_palette = False
        self._has_data = False
        self._data_closed = False

    def accept(self, kind: bytes, body: memoryview) -> None:
        if self._header is None:
            if kind != b"IHDR":
                raise _corrupt()
            self._header = _parse_header(body)
            self._budget = ScanlineBudget(self._header)
            return
        if kind == b"IDAT":
            self._accept_data(self._header, body)
            return
        if self._has_data:
            self._data_closed = True
        if kind == b"PLTE":
            self._accept_palette(self._header, body)
        elif kind == b"IHDR":
            raise _corrupt()
        elif kind == b"IEND":
            if len(body) != 0:
                raise _corrupt()
        elif kind[0] & 0x20 == 0:
            raise _corrupt()

    def _accept_palette(self, header: PngHeader, body: memoryview) -> None:
        if self._has_data or self._has_palette:
            raise _corrupt()
        _check_palette(header, body)
        self._has_palette = True

    def _accept_data(self, header: PngHeader, body: memoryview) -> None:
        if self._data_closed or self._inflater.eof:
            raise _corrupt()
        if header.color_type == PALETTE_REQUIRED and not self._has_palette:
            raise _corrupt()
        self._has_data = True
        self._inflate(body)

    def _inflate(self, body: memoryview) -> None:
        budget = self._budget
        if budget is None:
            raise _corrupt()
        pending: bytes | memoryview = body
        try:
            while True:
                produced = self._inflater.decompress(pending, INFLATE_STEP)
                budget.consume(produced)
                pending = self._inflater.unconsumed_tail
                if self._inflater.eof:
                    if self._inflater.unused_data:
                        raise _corrupt()
                    return
                if len(produced) < INFLATE_STEP and not pending:
                    return
        except zlib.error as exc:
            raise _corrupt() from exc

    def finish(self) -> tuple[int, int]:
        header = self._header
        budget = self._budget
        if header is None or budget is None or not self._has_data:
            raise _corrupt()
        if not self._inflater.eof or not budget.complete():
            raise _corrupt()
        return header.width, header.height


def parse_png(data: bytes) -> tuple[int, int]:
    if not data.startswith(PNG_SIGNATURE):
        raise _corrupt()
    reader = PngReader()
    for kind, body, end in _chunks(memoryview(data), len(PNG_SIGNATURE)):
        reader.accept(kind, body)
        if kind == b"IEND":
            if end != len(data):
                raise _corrupt()
            return reader.finish()
    raise _corrupt()
