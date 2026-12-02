import asyncio
import struct
import unicodedata
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.core.exceptions import AppException, ErrorCode
from app.platform.pdf.truetype import TrueTypeFont, load_truetype

_PAGE_WIDTH = 595
_PAGE_HEIGHT = 842
_MARGIN = 56
_TITLE_SIZE = 16
_HEADING_SIZE = 13
_BODY_SIZE = 11
_FOOTER_SIZE = 9
_LINE_SPACING = 1.4
_FOOTER_BASELINE = 36
_MAX_PAGES = 200
_BFCHAR_CHUNK = 100


@dataclass(frozen=True, slots=True)
class PdfSection:
    heading: str
    lines: Sequence[str]


@dataclass(frozen=True, slots=True)
class PdfDocument:
    title: str
    sections: Sequence[PdfSection]
    footer: str


class PdfRenderer(Protocol):
    async def render(self, document: PdfDocument) -> bytes: ...


@dataclass(frozen=True, slots=True)
class _Line:
    text: str
    size: int
    gap_before: float


def _clean(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text).replace("\t", " ")
    return "".join(
        character
        for character in normalized
        if character == "\n" or unicodedata.category(character) not in {"Cc", "Cf", "Cs", "Co", "Cn"}
    )


class _GlyphMap:
    def __init__(self, font: TrueTypeFont) -> None:
        self._font = font
        self._by_character: dict[str, int] = {}
        self.used: dict[int, str] = {}

    def glyph(self, character: str) -> int:
        cached = self._by_character.get(character)
        if cached is not None:
            return cached
        glyph_id = self._font.glyph_id(ord(character))
        shown = character
        if glyph_id == 0:
            shown = "?"
            glyph_id = self._font.glyph_id(ord("?"))
        self._by_character[character] = glyph_id
        self.used.setdefault(glyph_id, shown)
        return glyph_id

    def width(self, text: str, size: int) -> float:
        total = sum(self._font.advance(self.glyph(character)) for character in text)
        return total * size / self._font.units_per_em

    def hex_string(self, text: str) -> str:
        return "".join(f"{self.glyph(character):04X}" for character in text)


def _wrap(glyphs: _GlyphMap, text: str, size: int, max_width: float) -> list[str]:
    wrapped: list[str] = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split(" "):
            candidate = word if not current else f"{current} {word}"
            if glyphs.width(candidate, size) <= max_width:
                current = candidate
                continue
            if current:
                wrapped.append(current)
            current = ""
            for character in word:
                if glyphs.width(current + character, size) > max_width and current:
                    wrapped.append(current)
                    current = character
                else:
                    current += character
        wrapped.append(current)
    return wrapped


def _layout(glyphs: _GlyphMap, document: PdfDocument) -> list[_Line]:
    max_width = _PAGE_WIDTH - 2 * _MARGIN
    lines: list[_Line] = []

    def add(text: str, size: int, gap_before: float) -> None:
        for index, part in enumerate(_wrap(glyphs, _clean(text), size, max_width)):
            lines.append(_Line(part, size, gap_before if index == 0 else 0))

    add(document.title, _TITLE_SIZE, 0)
    for section in document.sections:
        add(section.heading, _HEADING_SIZE, _HEADING_SIZE)
        for body in section.lines:
            add(body, _BODY_SIZE, 3)
    return lines


def _paginate(lines: list[_Line], bottom: float) -> list[list[tuple[_Line, float]]]:
    pages: list[list[tuple[_Line, float]]] = [[]]
    cursor = _PAGE_HEIGHT - _MARGIN
    for line in lines:
        height = line.size * _LINE_SPACING
        needed = height + (line.gap_before if pages[-1] else 0)
        if cursor - needed < bottom and pages[-1]:
            pages.append([])
            cursor = _PAGE_HEIGHT - _MARGIN
            needed = height
        cursor -= needed
        pages[-1].append((line, cursor))
        if len(pages) > _MAX_PAGES:
            raise AppException(code=ErrorCode.FILE_TOO_LARGE)
    return pages


def _text_command(glyphs: _GlyphMap, text: str, size: int, x: float, y: float) -> str:
    if not text:
        return ""
    return f"BT /F1 {size} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm <{glyphs.hex_string(text)}> Tj ET\n"


def _pdf_string(text: str) -> str:
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


def _stream(dictionary: str, payload: bytes) -> bytes:
    compressed = zlib.compress(payload, 6)
    header = f"<< {dictionary} /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n"
    return header.encode("ascii") + compressed + b"\nendstream"


def _to_unicode_cmap(used: dict[int, str]) -> bytes:
    entries = sorted(used.items())
    blocks: list[str] = []
    for start in range(0, len(entries), _BFCHAR_CHUNK):
        chunk = entries[start : start + _BFCHAR_CHUNK]
        rows = "\n".join(
            f"<{glyph:04X}> <{character.encode('utf-16-be').hex().upper()}>"
            for glyph, character in chunk
        )
        blocks.append(f"{len(chunk)} beginbfchar\n{rows}\nendbfchar")
    body = "\n".join(blocks)
    cmap = (
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        f"{body}\n"
        "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend"
    )
    return cmap.encode("ascii")


def _assemble(objects: list[bytes]) -> bytes:
    output = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref_offset = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode("ascii")
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 8 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")
    return bytes(output)


def _build(font: TrueTypeFont, document: PdfDocument) -> bytes:
    glyphs = _GlyphMap(font)
    footer_lines = _wrap(
        glyphs,
        _clean(document.footer),
        _FOOTER_SIZE,
        _PAGE_WIDTH - 2 * _MARGIN,
    )
    footer_height = (len(footer_lines) + 1) * _FOOTER_SIZE * _LINE_SPACING
    bottom = _FOOTER_BASELINE + footer_height + 12
    pages = _paginate(_layout(glyphs, document), bottom)

    page_contents: list[bytes] = []
    for page_number, page in enumerate(pages, start=1):
        commands = [
            _text_command(glyphs, line.text, line.size, _MARGIN, y) for line, y in page
        ]
        footer_y = _FOOTER_BASELINE + footer_height - _FOOTER_SIZE * _LINE_SPACING
        for footer_line in footer_lines:
            commands.append(_text_command(glyphs, footer_line, _FOOTER_SIZE, _MARGIN, footer_y))
            footer_y -= _FOOTER_SIZE * _LINE_SPACING
        commands.append(
            _text_command(glyphs, f"Trang {page_number}/{len(pages)}", _FOOTER_SIZE, _MARGIN, footer_y)
        )
        page_contents.append("".join(commands).encode("ascii"))

    widths = " ".join(
        f"{glyph} [{font.scaled(font.advance(glyph))}]" for glyph in sorted(glyphs.used)
    )
    left, bottom_edge, right, top = (font.scaled(value) for value in font.bounding_box)
    first_page_object = 9
    kids = " ".join(f"{first_page_object + index * 2} 0 R" for index in range(len(pages)))

    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("ascii"),
        (
            b"<< /Type /Font /Subtype /Type0 /BaseFont /GioVangFont /Encoding /Identity-H "
            b"/DescendantFonts [4 0 R] /ToUnicode 7 0 R >>"
        ),
        (
            "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /GioVangFont "
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            f"/FontDescriptor 5 0 R /CIDToGIDMap /Identity /DW 1000 /W [{widths}] >>"
        ).encode("ascii"),
        (
            "<< /Type /FontDescriptor /FontName /GioVangFont /Flags 4 "
            f"/FontBBox [{left} {bottom_edge} {right} {top}] /ItalicAngle 0 "
            f"/Ascent {font.scaled(font.ascent)} /Descent {font.scaled(font.descent)} "
            f"/CapHeight {font.scaled(font.ascent)} /StemV 80 /FontFile2 6 0 R >>"
        ).encode("ascii"),
        _stream(f"/Length1 {len(font.data)}", font.data),
        _stream("", _to_unicode_cmap(glyphs.used)),
        f"<< /Title {_pdf_string(document.title)} /Producer {_pdf_string('Giờ Vàng')} >>".encode(
            "ascii"
        ),
    ]
    for index, content in enumerate(page_contents):
        content_object = first_page_object + index * 2 + 1
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_PAGE_WIDTH} {_PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_object} 0 R >>"
            ).encode("ascii")
        )
        objects.append(_stream("", content))
    return _assemble(objects)


class SimplePdfRenderer:
    def __init__(self, font_path: Path | None) -> None:
        self._font_path = font_path

    async def render(self, document: PdfDocument) -> bytes:
        if self._font_path is None:
            raise AppException(code=ErrorCode.SERVICE_UNAVAILABLE)
        font = load_truetype(self._font_path)
        return await asyncio.to_thread(self._render_with_font, font, document)

    @staticmethod
    def _render_with_font(font: TrueTypeFont, document: PdfDocument) -> bytes:
        try:
            return _build(font, document)
        except (struct.error, IndexError) as exc:
            raise AppException(code=ErrorCode.SERVICE_UNAVAILABLE) from exc


@lru_cache
def get_pdf_renderer() -> SimplePdfRenderer:
    return SimplePdfRenderer(get_settings().pdf_font_path)
