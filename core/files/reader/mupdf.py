"""Shared PyMuPDF interface for document and vector rendering."""

from collections.abc import Generator
from contextlib import contextmanager
from threading import Lock
from typing import Literal, Protocol, TypedDict, overload

from core.files.reader.exceptions import FileReadError
from core.imports import lazy_module, module_sdk
from core.types import JsonValue


class _PdfPixmap(Protocol):
    width: int
    height: int

    def tobytes(self, output: str) -> bytes: ...


class _PdfExtractedImage(TypedDict):
    image: bytes
    ext: str
    width: int
    height: int


class _PdfMatrix(Protocol):
    """Матрица масштаба страницы PDF."""


class PdfTable(Protocol):
    bbox: tuple[float, float, float, float]
    row_count: int
    col_count: int

    def extract(self) -> list[list[str | None]]: ...


class _PdfDrawing(TypedDict):
    type: str


class PdfTables(Protocol):
    tables: list[PdfTable]


class _PageBounds(Protocol):
    width: float
    height: float


class PdfPage(Protocol):
    rect: _PageBounds
    def get_drawings(self) -> list[_PdfDrawing]: ...
    def find_tables(self, *, paths: list[_PdfDrawing]) -> PdfTables: ...

    @overload
    def get_text(self, option: Literal["text"] = "text") -> str: ...

    @overload
    def get_text(self, option: Literal["dict"]) -> JsonValue: ...

    def get_text(self, option: str = "text") -> str | JsonValue: ...

    def get_images(self, *, full: bool) -> list[tuple[int, ...]]: ...
    def get_pixmap(self, *, matrix: _PdfMatrix, alpha: bool = False) -> _PdfPixmap: ...


class PdfDocument(Protocol):
    page_count: int
    needs_pass: bool

    def authenticate(self, password: str) -> int: ...
    def __getitem__(self, index: int) -> PdfPage: ...
    def extract_image(self, xref: int) -> _PdfExtractedImage: ...
    def embfile_count(self) -> int: ...
    def embfile_info(self, item: int) -> dict[str, object]: ...
    def embfile_get(self, item: int) -> bytes: ...
    def close(self) -> None: ...


class FitzModule(Protocol):
    def open(self, *, stream: bytes, filetype: str) -> PdfDocument: ...
    def Matrix(self, zoom_x: float, zoom_y: float) -> _PdfMatrix: ...


# MuPDF's native context is shared by PDF and SVG. Hold only while decoding,
# never across an await, a consumer yield, storage access or model inference.
_context = Lock()


@contextmanager
def render_document(raw: bytes, kind: Literal["pdf", "svg"]) -> Generator[tuple[FitzModule, PdfDocument]]:
    with _context:
        fitz = module_sdk(lazy_module("pymupdf"), FitzModule)
        try:
            doc = fitz.open(stream=raw, filetype=kind)
        except (RuntimeError, ValueError) as exc:
            raise FileReadError(f"Cannot open {kind.upper()}: invalid or incomplete data") from exc
        try:
            yield fitz, doc
        finally:
            doc.close()
