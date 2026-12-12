"""A very small, dependency-free PDF writer.

Enough of PDF 1.4 to produce a clean multi-page text report: Helvetica,
absolute-positioned lines, colour, word wrapping and a correct cross-reference
table. No external library is required, which keeps the deployment footprint
small and offline-friendly.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field

PAGE_WIDTH = 595
PAGE_HEIGHT = 842
MARGIN_X = 46
MARGIN_TOP = 58
MARGIN_BOTTOM = 48
LINE_FACTOR = 1.42

Color = tuple[float, float, float]
INK: Color = (0.09, 0.11, 0.16)
MUTED: Color = (0.36, 0.40, 0.47)
ACCENT: Color = (0.24, 0.29, 0.72)
SUCCESS: Color = (0.05, 0.45, 0.30)
WARNING: Color = (0.62, 0.42, 0.05)
DANGER: Color = (0.66, 0.16, 0.20)


@dataclass
class _Line:
    x: float
    y: float
    text: str
    font: str
    size: float
    color: Color


@dataclass
class _Page:
    lines: list[_Line] = field(default_factory=list)


def _escape(text: str) -> str:
    raw = text.encode("latin-1", "replace").decode("latin-1")
    return raw.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _char_width(size: float, bold: bool) -> float:
    return size * (0.55 if bold else 0.5)


class PDFDocument:
    def __init__(self, title: str = "IntentLock Report", footer: str = "IntentLock"):
        self.title = title
        self.footer = footer
        self.pages: list[_Page] = []
        self.y = 0.0
        self.page_index = 0
        self._new_page()

    # ------------------------------------------------------------------ pages
    def _new_page(self) -> None:
        self.pages.append(_Page())
        self.page_index = len(self.pages) - 1
        self.y = PAGE_HEIGHT - MARGIN_TOP
        if self.page_index > 0:
            self._footer_marker()

    def _footer_marker(self) -> None:
        page = self.pages[self.page_index]
        page.lines.append(
            _Line(
                MARGIN_X,
                26,
                f"{self.footer}  ·  page {self.page_index + 1}",
                "F1",
                8,
                MUTED,
            )
        )

    def _ensure(self, height: float) -> None:
        if self.y - height < MARGIN_BOTTOM:
            self._new_page()

    def _wrap(self, text: str, size: float, bold: bool, indent: float = 0.0) -> list[str]:
        max_width = PAGE_WIDTH - 2 * MARGIN_X - indent
        char_width = _char_width(size, bold)
        max_chars = max(20, int(max_width / char_width))
        lines: list[str] = []
        for raw_line in str(text).split("\n"):
            words = raw_line.split(" ")
            current = ""
            for word in words:
                candidate = f"{current} {word}".strip()
                if len(candidate) <= max_chars:
                    current = candidate
                    continue
                if current:
                    lines.append(current)
                while len(word) > max_chars:
                    lines.append(word[:max_chars])
                    word = word[max_chars:]
                current = word
            lines.append(current)
        return lines or [""]

    # --------------------------------------------------------------- content
    def text(
        self,
        value: str,
        *,
        size: float = 9.5,
        bold: bool = False,
        color: Color = INK,
        indent: float = 0.0,
        gap: float = 3.0,
    ) -> None:
        lines = self._wrap(value, size, bold, indent)
        line_height = size * LINE_FACTOR
        for line in lines:
            self._ensure(line_height)
            self.pages[self.page_index].lines.append(
                _Line(MARGIN_X + indent, self.y, line, "F2" if bold else "F1", size, color)
            )
            self.y -= line_height
        self.y -= gap

    def heading(self, value: str, level: int = 1) -> None:
        size = {1: 17, 2: 12.5, 3: 10.5}.get(level, 10)
        gap_before = {1: 10, 2: 8, 3: 5}.get(level, 4)
        self.y -= gap_before
        self._ensure(size * 2)
        self.text(
            value,
            size=size,
            bold=True,
            color=ACCENT if level <= 2 else INK,
            gap=4,
        )

    def key_values(self, pairs: list[tuple[str, str]]) -> None:
        for key, value in pairs:
            self.text(f"{key}: {value}", size=9, color=MUTED, gap=1)

    def divider(self) -> None:
        self._ensure(12)
        page = self.pages[self.page_index]
        page.lines.append(_Line(MARGIN_X, self.y, "_" * 96, "F1", 8, (0.78, 0.80, 0.84)))
        self.y -= 10

    def status_line(self, label: str, status: str, detail: str = "") -> None:
        color = {
            "satisfied": SUCCESS,
            "partial": WARNING,
            "missing": DANGER,
            "unverified": MUTED,
        }.get(status, INK)
        self._ensure(16)
        self.text(f"{label}  [{status.upper()}]", size=10, bold=True, color=color, gap=1)
        if detail:
            self.text(detail, size=9, color=INK, indent=10, gap=1)

    # ---------------------------------------------------------------- output
    def render(self) -> bytes:
        self._footer_marker()
        objects: list[bytes | None] = [None, None, None, None]  # catalog, pages, F1, F2
        objects[2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"

        page_refs: list[int] = []
        for page in self.pages:
            stream = self._page_stream(page)
            compressed = zlib.compress(stream.encode("latin-1", "replace"))
            objects.append(
                b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(compressed)
                + compressed
                + b"\nendstream"
            )
            content_ref = len(objects)
            objects.append(
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                    f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                    f"/Contents {content_ref} 0 R >>"
                ).encode("latin-1")
            )
            page_refs.append(len(objects))

        objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        kids = " ".join(f"{ref} 0 R" for ref in page_refs)
        objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_refs)} >>".encode("latin-1")

        output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: list[int] = []
        for index, payload in enumerate(objects, start=1):
            offsets.append(len(output))
            output += f"{index} 0 obj\n".encode("latin-1")
            output += payload or b"<< >>"
            output += b"\nendobj\n"

        xref_offset = len(output)
        count = len(objects) + 1
        output += f"xref\n0 {count}\n".encode("latin-1")
        output += b"0000000000 65535 f \n"
        for offset in offsets:
            output += f"{offset:010d} 00000 n \n".encode("latin-1")
        output += (
            f"trailer\n<< /Size {count} /Root 1 0 R /Info << /Title ({_escape(self.title)}) "
            f"/Producer (IntentLock) >> >>\nstartxref\n{xref_offset}\n%%EOF\n"
        ).encode("latin-1")
        return bytes(output)

    def _page_stream(self, page: _Page) -> str:
        chunks: list[str] = []
        for line in page.lines:
            if not line.text:
                continue
            red, green, blue = line.color
            chunks.append(f"{red:.3f} {green:.3f} {blue:.3f} rg")
            chunks.append(
                f"BT /{line.font} {line.size:.1f} Tf 1 0 0 1 {line.x:.2f} {line.y:.2f} Tm "
                f"({_escape(line.text)}) Tj ET"
            )
        return "\n".join(chunks)
