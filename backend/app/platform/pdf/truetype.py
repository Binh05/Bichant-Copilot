import struct
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.exceptions import AppException, ErrorCode

_SUPPORTED_SIGNATURES = {b"\x00\x01\x00\x00", b"true"}
_MAX_FONT_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class TrueTypeFont:
    data: bytes
    units_per_em: int
    ascent: int
    descent: int
    bounding_box: tuple[int, int, int, int]
    advances: tuple[int, ...]
    cmap_offset: int
    cmap_format: int

    def glyph_id(self, code_point: int) -> int:
        if self.cmap_format == 12:
            return _lookup_format_12(self.data, self.cmap_offset, code_point)
        return _lookup_format_4(self.data, self.cmap_offset, code_point)

    def advance(self, glyph_id: int) -> int:
        index = min(glyph_id, len(self.advances) - 1)
        return self.advances[index]

    def scaled(self, value: int) -> int:
        return round(value * 1000 / self.units_per_em)


def _tables(data: bytes) -> dict[bytes, tuple[int, int]]:
    count = struct.unpack_from(">H", data, 4)[0]
    tables: dict[bytes, tuple[int, int]] = {}
    for index in range(count):
        tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + index * 16)
        if offset + length > len(data):
            raise ValueError("Table exceeds font size")
        tables[tag] = (offset, length)
    return tables


def _select_cmap(data: bytes, cmap_offset: int) -> tuple[int, int]:
    count = struct.unpack_from(">H", data, cmap_offset + 2)[0]
    candidates: dict[tuple[int, int], int] = {}
    for index in range(count):
        platform, encoding, offset = struct.unpack_from(">HHI", data, cmap_offset + 4 + index * 8)
        candidates[(platform, encoding)] = cmap_offset + offset
    for key in ((3, 10), (0, 4), (0, 6), (3, 1), (0, 3), (0, 2), (0, 1), (0, 0)):
        if key in candidates:
            subtable = candidates[key]
            table_format = struct.unpack_from(">H", data, subtable)[0]
            if table_format in (4, 12):
                return subtable, table_format
    raise ValueError("No supported cmap")


def _lookup_format_4(data: bytes, subtable: int, code_point: int) -> int:
    if code_point > 0xFFFF:
        return 0
    segment_count = struct.unpack_from(">H", data, subtable + 6)[0] // 2
    end_codes = subtable + 14
    start_codes = end_codes + segment_count * 2 + 2
    deltas = start_codes + segment_count * 2
    range_offsets = deltas + segment_count * 2
    ends = struct.unpack_from(f">{segment_count}H", data, end_codes)
    index = bisect_left(ends, code_point)
    if index >= segment_count:
        return 0
    start = struct.unpack_from(">H", data, start_codes + index * 2)[0]
    if code_point < start:
        return 0
    delta = struct.unpack_from(">h", data, deltas + index * 2)[0]
    range_offset = struct.unpack_from(">H", data, range_offsets + index * 2)[0]
    if range_offset == 0:
        return (code_point + delta) & 0xFFFF
    position = range_offsets + index * 2 + range_offset + 2 * (code_point - start)
    glyph = struct.unpack_from(">H", data, position)[0]
    return 0 if glyph == 0 else (glyph + delta) & 0xFFFF


def _lookup_format_12(data: bytes, subtable: int, code_point: int) -> int:
    group_count = struct.unpack_from(">I", data, subtable + 12)[0]
    low, high = 0, group_count - 1
    while low <= high:
        middle = (low + high) // 2
        start, end, first_glyph = struct.unpack_from(">III", data, subtable + 16 + middle * 12)
        if code_point < start:
            high = middle - 1
        elif code_point > end:
            low = middle + 1
        else:
            return first_glyph + code_point - start
    return 0


def parse_truetype(data: bytes) -> TrueTypeFont:
    if data[:4] not in _SUPPORTED_SIGNATURES:
        raise ValueError("Unsupported font container")
    tables = _tables(data)
    for required in (b"head", b"hhea", b"hmtx", b"maxp", b"cmap", b"glyf", b"loca"):
        if required not in tables:
            raise ValueError("Missing font table")
    head, hhea, hmtx, maxp, cmap = (
        tables[b"head"][0],
        tables[b"hhea"][0],
        tables[b"hmtx"][0],
        tables[b"maxp"][0],
        tables[b"cmap"][0],
    )
    units_per_em = struct.unpack_from(">H", data, head + 18)[0]
    bounding_box = struct.unpack_from(">hhhh", data, head + 36)
    ascent, descent = struct.unpack_from(">hh", data, hhea + 4)
    metric_count = struct.unpack_from(">H", data, hhea + 34)[0]
    glyph_count = struct.unpack_from(">H", data, maxp + 4)[0]
    if units_per_em == 0 or metric_count == 0 or glyph_count == 0:
        raise ValueError("Invalid font metrics")
    advances = tuple(
        struct.unpack_from(">H", data, hmtx + index * 4)[0] for index in range(metric_count)
    )
    subtable, table_format = _select_cmap(data, cmap)
    return TrueTypeFont(
        data=data,
        units_per_em=units_per_em,
        ascent=ascent,
        descent=descent,
        bounding_box=bounding_box,
        advances=advances,
        cmap_offset=subtable,
        cmap_format=table_format,
    )


@lru_cache(maxsize=4)
def load_truetype(path: Path) -> TrueTypeFont:
    try:
        if path.stat().st_size > _MAX_FONT_BYTES:
            raise ValueError("Font is too large")
        return parse_truetype(path.read_bytes())
    except (OSError, ValueError, struct.error) as exc:
        raise AppException(code=ErrorCode.SERVICE_UNAVAILABLE) from exc
