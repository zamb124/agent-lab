"""A4 page, embedded Unicode font and text layout for platform documents."""

from io import BytesIO
from typing import final

from reportlab.pdfgen.canvas import Canvas

from core.files.writer.pdf_unicode_font import register_pdf_unicode_font

INK = "#161932"
MUTED = "#535973"
BLUE = "#4B39CB"


@final
class BusinessPDF:
    def __init__(self, title: str, author: str) -> None:
        self.stream = BytesIO()
        self.font = register_pdf_unicode_font()
        self.page = Canvas(self.stream, pagesize=(595, 842), invariant=1, pageCompression=1)
        self.page.setTitle(title)
        self.page.setAuthor(author)

    def label(self, x: float, y: float, value: str, size: float = 10, color: str = INK,
              *, right: bool = False, width: float = 0) -> None:
        if width:
            size *= min(1.0, width / max(1.0, self.page.stringWidth(value, self.font, size)))
        self.page.setFont(self.font, size)
        self.page.setFillColor(color)
        draw = self.page.drawRightString if right else self.page.drawString
        draw(x, 842 - y, value)

    def rows(self, text: str, width: int, size: float) -> list[str]:
        """Keep word boundaries where possible. Also wrap long names without spaces."""
        result: list[str] = []
        for paragraph in text.split("\n"):
            remaining = paragraph
            while remaining:
                low, high = 1, len(remaining)
                while low < high:
                    mid = (low + high + 1) // 2
                    if self.page.stringWidth(remaining[:mid], self.font, size) <= width:
                        low = mid
                    else:
                        high = mid - 1
                end = low
                if end < len(remaining):
                    boundary = remaining.rfind(" ", 0, end + 1)
                    if boundary > end // 2:
                        end = boundary
                result.append(remaining[:end])
                remaining = remaining[end:].lstrip(" ")
        return result

    def rule(self, y: int) -> None:
        self.page.setStrokeColor("#DADDEA")
        self.page.setLineWidth(.6)
        self.page.line(40, 842 - y, 555, 842 - y)

    def header(self, brand: str, section: str) -> None:
        self.page.setFillColor(BLUE)
        for x, y, h in ((40, 40, 18), (47, 36, 22), (54, 44, 14)):
            self.page.roundRect(x, 842 - y - h, 5, h, 2, stroke=0, fill=1)
        self.label(67, 57, brand, 20, width=290)
        self.label(555, 53, section, 9, BLUE, right=True)
        self.rule(78)

    def finish(self) -> bytes:
        self.page.showPage()
        self.page.save()
        return self.stream.getvalue()
