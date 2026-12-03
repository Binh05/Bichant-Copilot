import asyncio
import re
import zlib
from pathlib import Path

import pytest
from foundation_support import build_settings

from app.core.exceptions import AppException, ErrorCode
from app.platform.pdf.renderer import (
    PdfDocument,
    PdfSection,
    SimplePdfRenderer,
    get_pdf_renderer,
)

FONT_CANDIDATES = (
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)
FOOTER = "Tài liệu do Giờ Vàng hỗ trợ soạn, chưa phải đơn đã được gửi hoặc tiếp nhận chính thức."


def find_font() -> Path | None:
    return next((Path(candidate) for candidate in FONT_CANDIDATES if Path(candidate).is_file()), None)


requires_font = pytest.mark.skipif(find_font() is None, reason="no TrueType font with Vietnamese glyphs found")


def sample_document(line_count: int = 3) -> PdfDocument:
    return PdfDocument(
        title="Đơn đề nghị tra soát giao dịch",
        sections=[
            PdfSection(
                heading="Thông tin giao dịch",
                lines=[f"Giao dịch {index}: chuyển 1.500.000đ lúc 14:20 tới tài khoản •••• 1234" for index in range(line_count)],
            ),
            PdfSection(heading="Ghi chú", lines=["Người dùng đã xác nhận.\nDòng thứ hai với ký tự ờ ữ ỵ."]),
        ],
        footer=FOOTER,
    )


def render(path: Path | None, document: PdfDocument) -> bytes:
    return asyncio.run(SimplePdfRenderer(path).render(document))


def stream_payloads(pdf: bytes) -> list[bytes]:
    payloads = []
    for match in re.finditer(rb"stream\n(.*?)\nendstream", pdf, re.DOTALL):
        payloads.append(zlib.decompress(match.group(1)))
    return payloads


def test_missing_font_configuration_maps_to_service_unavailable() -> None:
    with pytest.raises(AppException) as captured:
        render(None, sample_document())
    assert captured.value.code == ErrorCode.SERVICE_UNAVAILABLE
    assert captured.value.status_code == 503


def test_unconfigured_default_renderer_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.platform.pdf.renderer.get_settings", lambda: build_settings())
    get_pdf_renderer.cache_clear()
    try:
        with pytest.raises(AppException) as captured:
            asyncio.run(get_pdf_renderer().render(sample_document()))
    finally:
        get_pdf_renderer.cache_clear()
    assert captured.value.code == ErrorCode.SERVICE_UNAVAILABLE


@pytest.mark.parametrize("content", [b"", b"not a font", b"\x00\x01\x00\x00" + b"\x00" * 40, b"OTTO" + b"\x00" * 64])
def test_invalid_font_file_maps_to_service_unavailable_without_path_leak(
    tmp_path: Path,
    content: bytes,
) -> None:
    font_path = tmp_path / "broken-font.ttf"
    font_path.write_bytes(content)
    with pytest.raises(AppException) as captured:
        render(font_path, sample_document())
    assert captured.value.code == ErrorCode.SERVICE_UNAVAILABLE
    assert "broken-font" not in captured.value.message


def test_nonexistent_font_path_maps_to_service_unavailable(tmp_path: Path) -> None:
    with pytest.raises(AppException) as captured:
        render(tmp_path / "missing.ttf", sample_document())
    assert captured.value.code == ErrorCode.SERVICE_UNAVAILABLE


@requires_font
def test_rendered_pdf_has_valid_structure_and_cross_reference_offsets() -> None:
    pdf = render(find_font(), sample_document())
    assert pdf.startswith(b"%PDF-1.7")
    assert pdf.rstrip().endswith(b"%%EOF")
    startxref = int(re.search(rb"startxref\n(\d+)\n%%EOF", pdf).group(1))
    assert pdf[startxref : startxref + 4] == b"xref"
    entries = re.findall(rb"(\d{10}) 00000 n \n", pdf[startxref:])
    assert entries
    for number, offset in enumerate(entries, start=1):
        assert pdf[int(offset) :].startswith(f"{number} 0 obj".encode())
    assert b"/FontFile2" in pdf
    assert b"/Identity-H" in pdf
    assert b"/Count 1" in pdf


@requires_font
def test_vietnamese_text_is_mapped_in_tounicode_and_footer_repeats_each_page() -> None:
    pdf = render(find_font(), sample_document(line_count=120))
    pages = int(re.search(rb"/Count (\d+)", pdf).group(1))
    assert pages >= 2
    cmap = next(payload for payload in stream_payloads(pdf) if b"beginbfchar" in payload).decode("ascii")
    for character in "ờữỵĐàá":
        assert f"<{ord(character):04X}>" in cmap
    contents = [payload for payload in stream_payloads(pdf) if payload.startswith(b"BT")]
    assert len(contents) == pages
    assert all(content.count(b"Tj") >= 3 for content in contents)


@requires_font
def test_rendering_is_deterministic_and_handles_unmapped_characters() -> None:
    document = PdfDocument(
        title="Tiêu đề \U0001f600 \u200b",
        sections=[PdfSection("Mục", ["a" * 400, "", "x\ty"])],
        footer=FOOTER,
    )
    first = render(find_font(), document)
    assert first == render(find_font(), document)
    assert first.startswith(b"%PDF")
