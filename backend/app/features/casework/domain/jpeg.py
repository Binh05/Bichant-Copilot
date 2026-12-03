import re
import struct
from dataclasses import dataclass

from app.features.casework.domain.errors import InvalidImage
from app.features.casework.domain.image_limits import require_dimensions

JPEG_SIGNATURE = b"\xff\xd8\xff"
MARKER_PREFIX = 0xFF
SOI = 0xD8
EOI = 0xD9
SOS = 0xDA
DQT = 0xDB
DRI = 0xDD
DHT = 0xC4
TEM = 0x01
STUFFED = 0x00
RESTART_FIRST = 0xD0
RESTART_COUNT = 8
SEGMENT_MARKERS_WITHOUT_LENGTH = frozenset({TEM, SOI, *range(RESTART_FIRST, RESTART_FIRST + RESTART_COUNT)})
PRECISIONS = {0xC0: frozenset({8}), 0xC1: frozenset({8, 12}), 0xC2: frozenset({8, 12})}
PROGRESSIVE_FRAME = 0xC2
UNSUPPORTED_FRAMES = frozenset(range(0xC3, 0xD0)) - {DHT}
COMPONENT_COUNTS = frozenset({1, 3, 4})
MAX_SAMPLING = 4
MAX_TABLE_ID = 3
MAX_SCAN_BAND = 63
MAX_SUCCESSIVE_APPROXIMATION = 13
SCAN_MARKER = re.compile(rb"\xff[^\x00]", re.DOTALL)


@dataclass(frozen=True, slots=True)
class Frame:
    marker: int
    width: int
    height: int
    component_ids: frozenset[int]


@dataclass(slots=True)
class Progress:
    frame: Frame | None = None
    has_quantization: bool = False
    has_huffman: bool = False
    restart_interval: int = 0
    scans: int = 0


def _corrupt() -> InvalidImage:
    return InvalidImage("corrupt")


def _next_marker(data: bytes, position: int) -> tuple[int, int]:
    size = len(data)
    if position >= size or data[position] != MARKER_PREFIX:
        raise _corrupt()
    while position < size and data[position] == MARKER_PREFIX:
        position += 1
    if position >= size:
        raise _corrupt()
    return data[position], position + 1


def _read_segment(data: bytes, position: int) -> tuple[bytes, int]:
    if position + 2 > len(data):
        raise _corrupt()
    length = struct.unpack(">H", data[position : position + 2])[0]
    if length < 2 or position + length > len(data):
        raise _corrupt()
    return data[position + 2 : position + length], position + length


def _parse_frame(marker: int, body: bytes) -> Frame:
    if len(body) < 6:
        raise _corrupt()
    precision, height, width, count = struct.unpack(">BHHB", body[:6])
    if precision not in PRECISIONS[marker] or count not in COMPONENT_COUNTS or len(body) != 6 + 3 * count:
        raise _corrupt()
    require_dimensions(width, height)
    ids: set[int] = set()
    for index in range(count):
        identifier, sampling, quantization = body[6 + 3 * index : 9 + 3 * index]
        horizontal, vertical = sampling >> 4, sampling & 0x0F
        if not (1 <= horizontal <= MAX_SAMPLING and 1 <= vertical <= MAX_SAMPLING):
            raise _corrupt()
        if quantization > MAX_TABLE_ID or identifier in ids:
            raise _corrupt()
        ids.add(identifier)
    return Frame(marker, width, height, frozenset(ids))


def _check_quantization(body: bytes) -> None:
    position = 0
    if not body:
        raise _corrupt()
    while position < len(body):
        precision, table = body[position] >> 4, body[position] & 0x0F
        if precision > 1 or table > MAX_TABLE_ID:
            raise _corrupt()
        position += 1 + 64 * (precision + 1)
    if position != len(body):
        raise _corrupt()


def _check_huffman(body: bytes) -> None:
    position = 0
    if not body:
        raise _corrupt()
    while position < len(body):
        if position + 17 > len(body):
            raise _corrupt()
        table_class, table = body[position] >> 4, body[position] & 0x0F
        symbols = sum(body[position + 1 : position + 17])
        if table_class > 1 or table > MAX_TABLE_ID or not 1 <= symbols <= 256:
            raise _corrupt()
        position += 17 + symbols
    if position != len(body):
        raise _corrupt()


def _check_scan_header(frame: Frame, body: bytes) -> None:
    if not body:
        raise _corrupt()
    count = body[0]
    if count < 1 or count > min(4, len(frame.component_ids)) or len(body) != 4 + 2 * count:
        raise _corrupt()
    selectors = [body[1 + 2 * index] for index in range(count)]
    if len(set(selectors)) != count or not set(selectors) <= frame.component_ids:
        raise _corrupt()
    for index in range(count):
        tables = body[2 + 2 * index]
        if tables >> 4 > MAX_TABLE_ID or tables & 0x0F > MAX_TABLE_ID:
            raise _corrupt()
    start, end, approximation = body[1 + 2 * count :]
    high, low = approximation >> 4, approximation & 0x0F
    if start > end or end > MAX_SCAN_BAND:
        raise _corrupt()
    if high > MAX_SUCCESSIVE_APPROXIMATION or low > MAX_SUCCESSIVE_APPROXIMATION:
        raise _corrupt()
    if frame.marker == PROGRESSIVE_FRAME:
        if (start == 0 and end != 0) or (start > 0 and count != 1):
            raise _corrupt()
    elif (start, end, approximation) != (0, MAX_SCAN_BAND, 0):
        raise _corrupt()


def _skip_scan(data: bytes, start: int, restart_interval: int) -> int:
    size = len(data)
    position = start
    expected_restart = 0
    while True:
        match = SCAN_MARKER.search(data, position)
        if match is None:
            raise _corrupt()
        marker_start = match.start()
        probe = marker_start + 1
        while probe < size and data[probe] == MARKER_PREFIX:
            probe += 1
        if probe >= size:
            raise _corrupt()
        marker = data[probe]
        position = probe + 1
        if marker == STUFFED:
            continue
        if RESTART_FIRST <= marker < RESTART_FIRST + RESTART_COUNT:
            if restart_interval == 0 or marker != RESTART_FIRST + expected_restart:
                raise _corrupt()
            expected_restart = (expected_restart + 1) % RESTART_COUNT
            continue
        if marker_start == start:
            raise _corrupt()
        return marker_start


def _read_scan(data: bytes, position: int, progress: Progress) -> int:
    frame = progress.frame
    if frame is None or not progress.has_quantization or not progress.has_huffman:
        raise _corrupt()
    body, after_header = _read_segment(data, position)
    _check_scan_header(frame, body)
    progress.scans += 1
    return _skip_scan(data, after_header, progress.restart_interval)


def _read_table_segment(marker: int, body: bytes, progress: Progress) -> None:
    if marker == DQT:
        _check_quantization(body)
        progress.has_quantization = True
    elif marker == DHT:
        _check_huffman(body)
        progress.has_huffman = True
    elif marker == DRI:
        if len(body) != 2:
            raise _corrupt()
        progress.restart_interval = struct.unpack(">H", body)[0]


def parse_jpeg(data: bytes) -> tuple[int, int]:
    if not data.startswith(JPEG_SIGNATURE):
        raise _corrupt()
    progress = Progress()
    position = 2
    while True:
        marker, position = _next_marker(data, position)
        if marker == EOI:
            if progress.frame is None or progress.scans == 0 or position != len(data):
                raise _corrupt()
            return progress.frame.width, progress.frame.height
        if marker in SEGMENT_MARKERS_WITHOUT_LENGTH or marker == STUFFED:
            raise _corrupt()
        if marker in UNSUPPORTED_FRAMES:
            raise InvalidImage("unsupported")
        if marker == SOS:
            position = _read_scan(data, position, progress)
            continue
        body, position = _read_segment(data, position)
        if marker in PRECISIONS:
            if progress.frame is not None:
                raise _corrupt()
            progress.frame = _parse_frame(marker, body)
        else:
            _read_table_segment(marker, body, progress)
