import struct
import zlib

import pytest

from app.features.casework.domain.errors import InvalidImage
from app.features.casework.domain.images import inspect_image
from app.features.casework.tests.images import (
    PNG_SIGNATURE,
    idat_chunks,
    jpeg_bytes,
    jpeg_frame,
    jpeg_scan_header,
    jpeg_segment,
    jpeg_tables,
    png_bytes,
    png_chunk,
    png_header,
    scanline_lengths,
    stuff,
    zlib_scanlines,
)
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
)

IEND = png_chunk(b"IEND", b"")


def assemble(*chunks: bytes) -> bytes:
    return PNG_SIGNATURE + b"".join(chunks)


def valid_png(width: int = 16, height: int = 8, **options: int) -> bytes:
    depth = options.get("depth", 8)
    color_type = options.get("color_type", 2)
    interlace = options.get("interlace", 0)
    palette = (png_chunk(b"PLTE", bytes(3 * (1 << min(depth, 8)))),) if color_type == 3 else ()
    stream = zlib_scanlines(scanline_lengths(width, height, depth, color_type, bool(interlace)))
    return assemble(png_header(width, height, depth, color_type, interlace), *palette, idat_chunks(stream), IEND)


def rejects(data: bytes, kind: str = "corrupt") -> None:
    with pytest.raises(InvalidImage) as raised:
        inspect_image(data)
    assert raised.value.kind == kind


@pytest.mark.parametrize(
    ("depth", "color_type", "interlace"),
    [
        (1, 0, 0),
        (2, 0, 0),
        (4, 0, 1),
        (8, 0, 0),
        (16, 0, 0),
        (8, 2, 0),
        (16, 2, 1),
        (1, 3, 0),
        (4, 3, 1),
        (8, 3, 0),
        (8, 4, 0),
        (16, 4, 1),
        (8, 6, 0),
        (16, 6, 1),
    ],
)
def test_png_accepts_every_supported_depth_color_and_interlace(depth: int, color_type: int, interlace: int) -> None:
    info = inspect_image(valid_png(13, 9, depth=depth, color_type=color_type, interlace=interlace))
    assert (info.mime_type, info.width, info.height) == ("image/png", 13, 9)


@pytest.mark.parametrize("size", [(1, 1), (1, 40), (40, 1), (3, 3), (7, 7), (9, 5)])
def test_png_interlaced_pass_arithmetic_matches_for_small_sizes(size: tuple[int, int]) -> None:
    assert inspect_image(valid_png(*size, interlace=1)).width == size[0]


def test_png_accepts_image_at_the_pixel_cap_without_inflating_more_than_declared() -> None:
    data = valid_png(8000, 5000, depth=1, color_type=0)
    assert len(data) < 5 * 1024 * 1024
    assert inspect_image(data).height == 5000


def test_png_with_private_ancillary_chunks_and_split_idat_is_accepted() -> None:
    stream = zlib_scanlines(scanline_lengths(64, 48, 8, 2, False))
    data = assemble(
        png_header(64, 48),
        png_chunk(b"tEXt", b"k\x00v"),
        idat_chunks(stream, piece=7),
        png_chunk(b"tIME", bytes(7)),
        IEND,
    )
    assert inspect_image(data).height == 48


def test_png_rejects_signature_only_and_header_only_files() -> None:
    rejects(PNG_SIGNATURE)
    rejects(PNG_SIGNATURE + b"junk")
    rejects(assemble(png_header(8, 8)))
    rejects(assemble(png_header(8, 8), IEND))


def test_png_rejects_ihdr_problems() -> None:
    stream = idat_chunks(zlib_scanlines(scanline_lengths(8, 8, 8, 2, False)))
    rejects(assemble(png_chunk(b"IDAT", b"x"), png_header(8, 8), stream, IEND))
    rejects(assemble(png_header(8, 8), png_header(8, 8), stream, IEND))
    rejects(assemble(png_chunk(b"IHDR", bytes(12)), stream, IEND))
    rejects(assemble(png_chunk(b"IHDR", bytes(14)), stream, IEND))
    for width, height in ((0, 8), (8, 0)):
        rejects(assemble(png_header(width, height), stream, IEND))
    rejects(assemble(png_header(8, 8, depth=4, color_type=2), stream, IEND))
    rejects(assemble(png_header(8, 8, depth=16, color_type=3), stream, IEND))
    rejects(assemble(png_header(8, 8, depth=3, color_type=0), stream, IEND))
    rejects(assemble(png_header(8, 8, color_type=5), stream, IEND))
    rejects(assemble(png_header(8, 8, interlace=2), stream, IEND))
    bad_method = png_chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 1, 0, 0))
    rejects(assemble(bad_method, stream, IEND))
    bad_filter = png_chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 1, 0))
    rejects(assemble(bad_filter, stream, IEND))


def test_png_enforces_dimension_caps_before_reading_pixel_data() -> None:
    stream = idat_chunks(zlib_scanlines(iter([2])))
    rejects(assemble(png_header(20_001, 1), stream, IEND), "pixel_limit")
    rejects(assemble(png_header(10_000, 10_000), stream, IEND), "pixel_limit")
    rejects(assemble(png_header(2**31, 2), stream, IEND), "corrupt")


def chunk_spans(data: bytes) -> list[tuple[bytes, int, int]]:
    spans = []
    position = len(PNG_SIGNATURE)
    while position < len(data):
        length = struct.unpack(">I", data[position : position + 4])[0]
        end = position + 12 + length
        spans.append((data[position + 4 : position + 8], position, end))
        position = end
    return spans


def test_png_rejects_bad_crc_in_any_chunk() -> None:
    good = valid_png()
    spans = chunk_spans(good)
    assert [kind for kind, _, _ in spans] == [b"IHDR", b"IDAT", b"IEND"]
    for _, start, end in spans:
        for offset in (start + 8, end - 1):
            tampered = bytearray(good)
            tampered[offset] ^= 0x01
            rejects(bytes(tampered))


def test_png_rejects_trailing_bytes_and_polyglot_payloads() -> None:
    good = valid_png()
    rejects(good + b"\x00")
    rejects(good + b"PK\x03\x04" + bytes(64))
    rejects(good + good)
    rejects(good + b"<?php system($_GET[0]); ?>")


def test_png_rejects_truncation_at_every_boundary() -> None:
    good = valid_png()
    for cut in (len(PNG_SIGNATURE) + 5, 33, 45, len(good) - 13, len(good) - 12, len(good) - 1):
        rejects(good[:cut])


def test_png_rejects_chunk_structure_violations() -> None:
    stream = zlib_scanlines(scanline_lengths(8, 8, 8, 2, False))
    header = png_header(8, 8)
    data = idat_chunks(stream)
    rejects(assemble(header, data, IEND, IEND))
    rejects(assemble(header, data, png_chunk(b"IEND", b"x")))
    rejects(assemble(header, data, png_chunk(b"IHDR", bytes(13)), IEND))
    rejects(assemble(header, png_chunk(b"IDAT", stream[:5]), png_chunk(b"tEXt", b"a"), png_chunk(b"IDAT", stream[5:]), IEND))
    rejects(assemble(header, png_chunk(b"CRIT", b""), data, IEND))
    rejects(assemble(header, png_chunk(b"te\x01t", b""), data, IEND))
    rejects(assemble(header, png_chunk(b"tExt", b""), data, IEND))
    rejects(assemble(header, data, png_chunk(b"PLTE", bytes(3)), IEND))
    rejects(assemble(header, png_chunk(b"PLTE", bytes(4)), data, IEND))
    rejects(assemble(header, png_chunk(b"PLTE", b""), data, IEND))
    rejects(assemble(header, png_chunk(b"PLTE", bytes(3)), png_chunk(b"PLTE", bytes(3)), data, IEND))


def test_png_chunk_length_must_fit_inside_the_file() -> None:
    header = png_header(8, 8)
    oversized = struct.pack(">I", 0x7FFFFFFF) + b"IDAT" + bytes(20)
    rejects(assemble(header, oversized))
    rejects(assemble(header, struct.pack(">I", 2**32 - 1) + b"IDAT" + bytes(20)))
    rejects(assemble(header, struct.pack(">I", 50) + b"IDAT" + bytes(10)))


def test_png_bounds_the_chunk_count() -> None:
    stream = zlib_scanlines(scanline_lengths(8, 8, 8, 2, False))
    filler = png_chunk(b"tEXt", b"")
    rejects(assemble(png_header(8, 8), filler * 5000, idat_chunks(stream), IEND))


def test_png_palette_image_requires_a_palette_before_data() -> None:
    stream = idat_chunks(zlib_scanlines(scanline_lengths(8, 8, 8, 3, False)))
    rejects(assemble(png_header(8, 8, 8, 3), stream, IEND))
    rejects(assemble(png_header(8, 8, 2, 3), png_chunk(b"PLTE", bytes(3 * 5)), stream, IEND))
    gray = idat_chunks(zlib_scanlines(scanline_lengths(8, 8, 8, 0, False)))
    rejects(assemble(png_header(8, 8, 8, 0), png_chunk(b"PLTE", bytes(3)), gray, IEND))


def test_png_rejects_malformed_zlib_streams() -> None:
    header = png_header(8, 8)
    full = zlib_scanlines(scanline_lengths(8, 8, 8, 2, False))
    rejects(assemble(header, png_chunk(b"IDAT", b"not zlib at all"), IEND))
    rejects(assemble(header, png_chunk(b"IDAT", full[:-6]), IEND))
    corrupt = bytearray(full)
    corrupt[len(corrupt) // 2] ^= 0xFF
    rejects(assemble(header, png_chunk(b"IDAT", bytes(corrupt)), IEND))
    rejects(assemble(header, png_chunk(b"IDAT", b""), IEND))
    rejects(assemble(header, png_chunk(b"IDAT", full + b"trailing"), IEND))
    rejects(assemble(header, png_chunk(b"IDAT", full), png_chunk(b"IDAT", b"\x00"), IEND))


def test_png_rejects_pixel_stream_that_is_shorter_or_longer_than_declared() -> None:
    header = png_header(8, 8)
    short = zlib_scanlines(scanline_lengths(8, 7, 8, 2, False))
    rejects(assemble(header, idat_chunks(short), IEND))
    extra = zlib_scanlines(scanline_lengths(8, 9, 8, 2, False))
    rejects(assemble(header, idat_chunks(extra), IEND))
    one_more_byte = zlib_scanlines(iter([25] * 8 + [2]))
    rejects(assemble(header, idat_chunks(one_more_byte), IEND))
    one_less_byte = zlib_scanlines(iter([25] * 7 + [24]))
    rejects(assemble(header, idat_chunks(one_less_byte), IEND))


def test_png_rejects_invalid_scanline_filter_bytes() -> None:
    header = png_header(8, 8)
    for filter_type in (5, 255):
        stream = zlib_scanlines(scanline_lengths(8, 8, 8, 2, False), filter_type)
        rejects(assemble(header, idat_chunks(stream), IEND))
    raw = bytearray(b"".join(bytes(length) for length in scanline_lengths(8, 8, 8, 2, False)))
    raw[25 * 5] = 9
    rejects(assemble(header, idat_chunks(zlib.compress(bytes(raw))), IEND))


def test_png_decompression_bomb_is_stopped_without_inflating_everything() -> None:
    compressor = zlib.compressobj(9)
    stream = bytearray()
    block = bytes(1024 * 1024)
    for _ in range(256):
        stream += compressor.compress(block)
    stream += compressor.flush()
    assert len(stream) < 1024 * 1024
    rejects(assemble(png_header(64, 48), idat_chunks(bytes(stream)), IEND))
    rejects(assemble(png_header(1, 1), idat_chunks(bytes(stream)), IEND))


def test_png_declared_huge_image_with_tiny_stream_is_rejected() -> None:
    stream = zlib_scanlines(iter([10]))
    rejects(assemble(png_header(8000, 5000), idat_chunks(stream), IEND))


def valid_jpeg(**options: int) -> bytes:
    return jpeg_bytes(b"data", 640, 480, **options)


def jpeg_with(*parts: bytes) -> bytes:
    return b"\xff\xd8" + b"".join(parts)


def test_jpeg_accepts_valid_baseline_stuffing_restarts_and_fill_bytes() -> None:
    assert inspect_image(valid_jpeg()).width == 640
    stuffed = jpeg_bytes(entropy=b"\x12\xff\x00\x34\xff\x00\xff\x00")
    assert inspect_image(stuffed).height == 48
    restarts = jpeg_bytes(entropy=b"\x12\xff\xd0\x34\xff\xd1\x56\xff\xd2\x78", restart_interval=2)
    assert inspect_image(restarts).width == 64
    wrapped = jpeg_bytes(entropy=b"\x12" + b"".join(b"\xff" + bytes([0xD0 + i % 8]) + b"\x01" for i in range(10)), restart_interval=1)
    assert inspect_image(wrapped).width == 64
    padded = b"\xff\xd8" + b"\xff\xff" + jpeg_segment(0xE0, b"JFIF\x00") + b"\xff" + jpeg_tables()
    padded += jpeg_frame(32, 32) + jpeg_scan_header() + b"\x01\xff\xff\xd9"
    assert inspect_image(padded).width == 32


def test_jpeg_accepts_progressive_with_multiple_scans() -> None:
    dc = jpeg_segment(0xDA, b"\x03\x01\x00\x02\x11\x03\x11\x00\x00\x01")
    ac = jpeg_segment(0xDA, b"\x01\x01\x00\x01\x3f\x00")
    data = jpeg_with(
        jpeg_tables(), jpeg_frame(64, 48, marker=0xC2), dc, b"\x12\x34", ac, b"\x56\xff\x00\x78", b"\xff\xd9"
    )
    assert inspect_image(data).height == 48


def test_jpeg_progressive_scan_bands_are_validated() -> None:
    frame = jpeg_frame(64, 48, marker=0xC2)
    for header in (
        b"\x01\x01\x00\x05\x02\x00",
        b"\x01\x01\x00\x01\x40\x00",
        b"\x01\x01\x00\x01\x3f\xee",
        b"\x03\x01\x00\x02\x11\x03\x11\x00\x05\x00",
        b"\x03\x01\x00\x02\x11\x03\x11\x00\x00\xe0",
    ):
        rejects(jpeg_with(jpeg_tables(), frame, jpeg_segment(0xDA, header), b"\x12", b"\xff\xd9"))


def test_jpeg_accepts_extended_sequential_twelve_bit_frames() -> None:
    data = jpeg_with(jpeg_tables(), jpeg_frame(64, 48, marker=0xC1, precision=12), jpeg_scan_header(), b"\x12", b"\xff\xd9")
    assert inspect_image(data).width == 64


def test_jpeg_rejects_missing_or_truncated_structure() -> None:
    rejects(b"\xff\xd8\xff")
    rejects(b"\xff\xd8\xff\xe0\x00\x10JFIF")
    good = valid_jpeg()
    rejects(good[:-2])
    rejects(good[:-1])
    rejects(good[: good.index(b"\xff\xda")])
    rejects(good[: good.index(b"\xff\xda") + 6])
    rejects(good.replace(b"\xff\xd9", b""))
    rejects(jpeg_with(jpeg_tables(), jpeg_frame(64, 48), b"\xff\xd9"))
    rejects(jpeg_with(jpeg_tables(), jpeg_scan_header(), b"\x12", b"\xff\xd9"))
    rejects(jpeg_with(jpeg_frame(64, 48), jpeg_scan_header(), b"\x12", b"\xff\xd9"))
    rejects(jpeg_with(jpeg_segment(0xDB, b"\x00" + bytes(64)), jpeg_frame(64, 48), jpeg_scan_header(), b"\x12", b"\xff\xd9"))
    rejects(jpeg_with(jpeg_tables(), jpeg_frame(64, 48), jpeg_scan_header(), b"\xff\xd9"))


def test_jpeg_rejects_trailing_bytes_and_polyglot_payloads() -> None:
    good = valid_jpeg()
    rejects(good + b"\x00")
    rejects(good + b"PK\x03\x04" + bytes(32))
    rejects(good + good)
    rejects(good + b"\xff\xd9")
    rejects(good + b"<script>alert(1)</script>")


def test_jpeg_rejects_bad_segment_lengths() -> None:
    tables, frame, scan = jpeg_tables(), jpeg_frame(64, 48), jpeg_scan_header()
    tail = b"\x12\xff\xd9"
    rejects(jpeg_with(b"\xff\xe0\x00\x00", tables, frame, scan, tail))
    rejects(jpeg_with(b"\xff\xe0\x00\x01", tables, frame, scan, tail))
    rejects(jpeg_with(b"\xff\xe0\xff\xff" + bytes(10), tables, frame, scan, tail))
    rejects(jpeg_with(b"\xff\xe0\x00\x20JFIF", tables, frame, scan, tail))
    rejects(jpeg_with(b"\xff\xfe"))
    rejects(jpeg_with(b"\xff\xfe\x00"))
    bad_frame = bytearray(frame)
    bad_frame[3] += 1
    rejects(jpeg_with(tables, bytes(bad_frame), scan, tail))
    bad_scan = bytearray(scan)
    bad_scan[3] -= 1
    rejects(jpeg_with(tables, frame, bytes(bad_scan), tail))


def test_jpeg_rejects_invalid_tables_and_scan_headers() -> None:
    frame, scan, tail = jpeg_frame(64, 48), jpeg_scan_header(), b"\x12\xff\xd9"
    huffman = jpeg_segment(0xC4, b"\x00" + bytes([1] + [0] * 15) + b"\x00")
    quantization = jpeg_segment(0xDB, b"\x00" + bytes([16] * 64))
    rejects(jpeg_with(jpeg_segment(0xDB, b"\x00" + bytes(10)), huffman, frame, scan, tail))
    rejects(jpeg_with(jpeg_segment(0xDB, b"\x40" + bytes(64)), huffman, frame, scan, tail))
    rejects(jpeg_with(quantization, jpeg_segment(0xC4, b"\x00" + bytes(16)), frame, scan, tail))
    rejects(jpeg_with(quantization, jpeg_segment(0xC4, b"\x00" + bytes([2] + [0] * 15) + b"\x00"), frame, scan, tail))
    rejects(jpeg_with(quantization, jpeg_segment(0xC4, b"\x20" + bytes([1] + [0] * 15) + b"\x00"), frame, scan, tail))
    rejects(jpeg_with(quantization, huffman, jpeg_segment(0xDD, b"\x00"), frame, scan, tail))
    rejects(jpeg_with(quantization, huffman, frame, jpeg_segment(0xDA, b"\x03\x01\x00\x09\x11\x03\x11\x00\x3f\x00"), tail))
    rejects(jpeg_with(quantization, huffman, frame, jpeg_segment(0xDA, b"\x01\x01\x00\x20\x3f\x00"), tail))
    rejects(jpeg_with(quantization, huffman, frame, jpeg_scan_header(5, 1), tail))
    rejects(jpeg_with(quantization, huffman, frame, jpeg_scan_header(0, 64), tail))
    rejects(jpeg_with(quantization, huffman, frame, jpeg_scan_header(1, 63), tail))
    rejects(jpeg_with(quantization, huffman, frame, jpeg_scan_header(0, 63, 0xFF), tail))
    rejects(jpeg_with(quantization, huffman, frame, jpeg_segment(0xDA, b"\x00" + bytes(3)), tail))


def test_jpeg_rejects_bad_frame_headers() -> None:
    scan, tail = jpeg_scan_header(), b"\x12\xff\xd9"
    tables = jpeg_tables()
    duplicate = jpeg_frame(64, 48)
    rejects(jpeg_with(tables, duplicate, duplicate, scan, tail))
    rejects(jpeg_with(tables, jpeg_frame(0, 48), scan, tail))
    rejects(jpeg_with(tables, jpeg_frame(64, 0), scan, tail))
    rejects(jpeg_with(tables, jpeg_frame(64, 48, precision=16), scan, tail))
    rejects(jpeg_with(tables, jpeg_frame(64, 48, precision=12), scan, tail))
    rejects(jpeg_with(tables, jpeg_segment(0xC0, struct.pack(">BHHB", 8, 48, 64, 2) + bytes(6)), scan, tail))
    rejects(jpeg_with(tables, jpeg_segment(0xC0, struct.pack(">BHHB", 8, 48, 64, 3) + b"\x01\x22\x00\x01\x11\x01\x01\x11\x01"), scan, tail))
    rejects(jpeg_with(tables, jpeg_segment(0xC0, struct.pack(">BHHB", 8, 48, 64, 3) + b"\x01\x52\x00\x02\x11\x01\x03\x11\x01"), scan, tail))
    rejects(jpeg_with(tables, jpeg_segment(0xC0, struct.pack(">BHHB", 8, 48, 64, 3) + b"\x01\x22\x09\x02\x11\x01\x03\x11\x01"), scan, tail))


def test_jpeg_enforces_dimension_caps_and_unsupported_frame_types() -> None:
    tables, scan, tail = jpeg_tables(), jpeg_scan_header(), b"\x12\xff\xd9"
    rejects(jpeg_with(tables, jpeg_frame(20_001, 10), scan, tail), "pixel_limit")
    rejects(jpeg_with(tables, jpeg_frame(10_000, 10_000), scan, tail), "pixel_limit")
    assert inspect_image(jpeg_with(tables, jpeg_frame(8000, 5000), scan, tail)).width == 8000
    for marker in (0xC3, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF):
        rejects(jpeg_with(tables, jpeg_segment(marker, bytes(15)), scan, tail), "unsupported")


def test_jpeg_restart_and_stuffing_edge_cases_are_rejected() -> None:
    rejects(jpeg_bytes(entropy=b"\x12\xff\xd0\x34"))
    rejects(jpeg_bytes(entropy=b"\x12\xff\xd1\x34", restart_interval=2))
    rejects(jpeg_bytes(entropy=b"\x12\xff\xd0\x34\xff\xd0\x56", restart_interval=2))
    rejects(jpeg_bytes(entropy=b"\x12\xff\xd0\xff\xd2\x56", restart_interval=2))
    rejects(jpeg_bytes(entropy=b"\xff\xd9"))
    rejects(jpeg_bytes(entropy=b""))
    rejects(jpeg_bytes(entropy=b"\x12\xff\xd8\x34"))
    rejects(jpeg_bytes(entropy=b"\x12\xff\x01\x34"))
    rejects(jpeg_bytes(entropy=b"\x12\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"))
    assert stuff(b"\xff") == b"\xff\x00"


def test_jpeg_marker_hidden_in_entropy_data_cannot_end_the_image_early() -> None:
    hidden = jpeg_bytes(entropy=b"\x12\xff\x00\xd9\x34")
    assert inspect_image(hidden).width == 64
    early = jpeg_bytes(entropy=b"\x12\xff\xd9\x34")
    rejects(early)


def test_jpeg_two_scan_baseline_with_extra_eoi_inside_is_not_accepted() -> None:
    rejects(jpeg_with(jpeg_tables(), jpeg_frame(64, 48), jpeg_scan_header(), b"\x12\xff\xd9", b"\xff\xd8", b"\xff\xd9"))


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x00" * 32,
        b"GIF89a" + bytes(40),
        b"RIFF\x00\x00\x00\x00WEBPVP8 ",
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        b"%PDF-1.7\n",
        b"BM" + bytes(60),
    ],
)
def test_other_formats_are_unsupported(data: bytes) -> None:
    rejects(data, "unsupported")


def test_size_limit_applies_before_parsing() -> None:
    rejects(valid_png() + bytes(5 * 1024 * 1024), "too_large")
    rejects(jpeg_bytes(b"\x00" * (5 * 1024 * 1024)), "too_large")


def upload_status(case: CaseClient, data: bytes, content_type: str = "image/png") -> tuple[int, str | None]:
    response = case.call("POST", "/evidence/images", files=[("files", ("shot.png", data, content_type))])
    body = assert_envelope(response)
    return response.status_code, None if body["success"] else body["error"]["code"]


def test_upload_rejects_malformed_images_without_storing_or_leaking_content() -> None:
    client, world = build_client()
    case = create_case(client, world)
    good = png_bytes(b"ok")
    cases = {
        "truncated": good[:-20],
        "trailing": good + b"PK\x03\x04",
        "header_only": PNG_SIGNATURE + png_header(8, 8),
        "bad_crc": good[:40] + bytes([good[40] ^ 1]) + good[41:],
        "jpeg_truncated": jpeg_bytes(b"x")[:-2],
        "jpeg_trailing": jpeg_bytes(b"x") + b"junk",
    }
    for name, data in cases.items():
        response = case.call("POST", "/evidence/images", files=[("files", (f"{name}.png", data, "image/png"))])
        assert response.status_code == 415, name
        assert error_code(response) == "UNSUPPORTED_MEDIA_TYPE"
        error = response.json()["error"]
        assert error["details"] == []
        assert name not in str(error) and "PK" not in str(error)
    assert world.storage.objects == {}
    assert world.store.state.evidence == {}


def test_upload_rejects_the_whole_batch_when_one_image_is_malformed() -> None:
    client, world = build_client()
    case = create_case(client, world)
    response = case.upload(png_bytes(b"fine"), png_bytes(b"bad")[:-1])
    assert response.status_code == 415
    assert world.storage.objects == {} and world.store.state.evidence == {}


def test_upload_pixel_cap_maps_to_file_too_large_and_valid_jpeg_still_uploads() -> None:
    client, world = build_client()
    case = create_case(client, world)
    huge = assemble(png_header(10_000, 10_000), idat_chunks(zlib_scanlines(iter([2]))), IEND)
    assert upload_status(case, huge) == (413, "FILE_TOO_LARGE")
    assert upload_status(case, jpeg_bytes(b"ok"), "image/jpeg")[0] == 201
