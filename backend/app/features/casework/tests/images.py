import struct
import zlib
from collections.abc import Iterator

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
IDAT_PIECE = 8192
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
PASSES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
DIMENSION_CEILING = 4_000_000


def png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png_header(width: int, height: int, depth: int = 8, color_type: int = 2, interlace: int = 0) -> bytes:
    return png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, color_type, 0, 0, interlace))


def scanline_lengths(width: int, height: int, depth: int, color_type: int, interlaced: bool) -> Iterator[int]:
    bits = CHANNELS[color_type] * depth
    for x0, y0, dx, dy in PASSES if interlaced else ((0, 0, 1, 1),):
        columns = max(0, -(-(width - x0) // dx))
        rows = max(0, -(-(height - y0) // dy))
        if columns and rows:
            yield from [1 + (columns * bits + 7) // 8] * rows


def zlib_scanlines(lengths: Iterator[int], filter_type: int = 0) -> bytes:
    compressor = zlib.compressobj(1)
    parts = [compressor.compress(bytes([filter_type]) + bytes(length - 1)) for length in lengths]
    parts.append(compressor.flush())
    return b"".join(parts)


def idat_chunks(stream: bytes, piece: int = IDAT_PIECE) -> bytes:
    return b"".join(png_chunk(b"IDAT", stream[offset : offset + piece]) for offset in range(0, max(len(stream), 1), piece))


def png_bytes(
    salt: bytes = b"",
    width: int = 64,
    height: int = 48,
    *,
    depth: int = 8,
    color_type: int = 2,
    interlaced: bool = False,
) -> bytes:
    oversized = width * height > DIMENSION_CEILING or max(width, height) > 20_000
    lengths = iter([2]) if oversized else scanline_lengths(width, height, depth, color_type, interlaced)
    palette = png_chunk(b"PLTE", bytes(3 * (1 << min(depth, 8)))) if color_type == 3 else b""
    return (
        PNG_SIGNATURE
        + png_header(width, height, depth, color_type, int(interlaced))
        + png_chunk(b"tEXt", b"salt\x00" + salt)
        + palette
        + idat_chunks(zlib_scanlines(lengths))
        + png_chunk(b"IEND", b"")
    )


def jpeg_segment(marker: int, body: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(body) + 2) + body


def jpeg_tables() -> bytes:
    quantization = jpeg_segment(0xDB, b"\x00" + bytes([16] * 64))
    huffman = jpeg_segment(0xC4, b"\x00" + bytes([1] + [0] * 15) + b"\x00")
    return quantization + huffman


def jpeg_frame(width: int, height: int, marker: int = 0xC0, precision: int = 8) -> bytes:
    components = b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return jpeg_segment(marker, struct.pack(">BHHB", precision, height, width, 3) + components)


def jpeg_scan_header(start: int = 0, end: int = 63, approximation: int = 0) -> bytes:
    return jpeg_segment(0xDA, b"\x03\x01\x00\x02\x11\x03\x11" + bytes([start, end, approximation]))


def stuff(entropy: bytes) -> bytes:
    return entropy.replace(b"\xff", b"\xff\x00")


def jpeg_bytes(
    salt: bytes = b"",
    width: int = 64,
    height: int = 48,
    *,
    restart_interval: int = 0,
    entropy: bytes | None = None,
) -> bytes:
    app0 = jpeg_segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
    restart = jpeg_segment(0xDD, struct.pack(">H", restart_interval)) if restart_interval else b""
    body = entropy if entropy is not None else b"\x12" + stuff(salt)
    return (
        b"\xff\xd8"
        + app0
        + jpeg_tables()
        + restart
        + jpeg_frame(width, height)
        + jpeg_scan_header()
        + body
        + b"\xff\xd9"
    )
