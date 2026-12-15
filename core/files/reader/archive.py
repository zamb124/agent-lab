"""Bounded archive directories. Entry names are display labels, never filesystem paths."""

from __future__ import annotations

import fnmatch
import gzip
import stat
import tarfile
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo
from zlib import error as ZlibError

from core.files.reader.exceptions import FileReadError

_MAX_BYTES = 64 * 1024 * 1024
_MAX_ENTRIES = 4096


@dataclass
class ArchiveBudget:
    remaining_bytes: int = _MAX_BYTES
    remaining_entries: int = _MAX_ENTRIES

    def reserve(self, *, entries: int = 0, size: int = 0) -> None:
        if entries > self.remaining_entries or entries < 0:
            raise FileReadError("Archive entry limit exceeded")
        if size > self.remaining_bytes or size < 0:
            raise FileReadError("Archive expansion limit exceeded")
        self.remaining_entries -= entries
        self.remaining_bytes -= size


@dataclass(frozen=True)
class ArchiveEntry:
    index: int
    name: str
    size: int
    content: bytes | None
    error: str | None = None


def _validate_name(name: str) -> None:
    path = PureWindowsPath(name)
    if (
        path.anchor
        or ".." in path.parts
        or not path.parts
        or ":" in name
        or any(ord(char) < 32 for char in name)
        or len(name) > 1024
    ):
        raise FileReadError("Unsafe archive entry name")


def _validate(info: ZipInfo) -> None:
    _validate_name(info.orig_filename)
    mode = info.external_attr >> 16
    if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise FileReadError("ZIP links and special files are forbidden")
    if info.file_size > max(1_048_576, info.compress_size * 200):
        raise FileReadError("ZIP compression ratio exceeds limit")


def _member_error(info: ZipInfo) -> str | None:
    if info.flag_bits & 1:
        return "Encrypted ZIP entry"
    if info.volume:
        return "Multi-volume ZIP entry"
    if info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
        return "Unsupported ZIP compression"
    return None


def office_xml(data: bytes) -> ElementTree.Element:
    try:
        xml = data.decode("utf-8-sig")
        if "<!DOCTYPE" in xml or "\x00" in xml:
            raise FileReadError("Unsupported Office XML declaration")
        return ElementTree.fromstring(xml)
    except (UnicodeError, ElementTree.ParseError) as exc:
        raise FileReadError("Invalid Office XML") from exc


def office_units(raw: bytes, suffix: str) -> list[str]:
    """Read only the ordered sheet/slide index, including empty units."""
    if suffix == ".xlsx":
        path, selector, key = "xl/workbook.xml", "{*}sheets/{*}sheet", "name"
    elif suffix == ".pptx":
        path, selector, key = "ppt/presentation.xml", "{*}sldIdLst/{*}sldId", "id"
    else:
        raise FileReadError("Unsupported Office index")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            indexes = [entry for entry in archive.infolist() if entry.filename == path]
            if len(indexes) != 1:
                raise FileReadError("Missing or ambiguous Office index")
            entry = indexes[0]
            _validate(entry)
            if error := _member_error(entry):
                raise FileReadError(error)
            if entry.file_size > 4 * 1024 * 1024:
                raise FileReadError("Office index exceeds limit")
            root = office_xml(archive.read(entry))
            units = [item.attrib[key] for item in root.findall(selector)]
            if len(units) != len(set(units)) or "" in units:
                raise FileReadError("Ambiguous Office page identifiers")
            return units
    except (
        BadZipFile,
        ZlibError,
        EOFError,
        NotImplementedError,
        ElementTree.ParseError,
        KeyError,
        UnicodeError,
        ValueError,
    ) as exc:
        raise FileReadError("Invalid Office index") from exc


def read_archive(
    raw: bytes,
    budget: ArchiveBudget,
    *,
    name: str,
    exclude: list[str] | None = None,
    prefix: str = "",
    start: int = 0,
    end: int = -1,
    expand: int = 0,
) -> list[ArchiveEntry]:
    if len(raw) > _MAX_BYTES:
        raise FileReadError("Archive exceeds input limit")
    files: list[ArchiveEntry] = []

    def selected(index: int, member_name: str) -> bool:
        return (
            start <= index < start + expand
            and (end < 0 or index <= end)
            and not any(
                fnmatch.fnmatchcase(prefix + member_name, pattern) for pattern in exclude or []
            )
        )

    suffix = Path(name).suffix.lower()
    try:
        if suffix == ".gz":
            # A single gzip stream has no directory. Decompress within the shared
            # tree budget, ignoring the untrusted path embedded in the header.
            with gzip.GzipFile(fileobj=BytesIO(raw), mode="rb") as stream:
                raw = stream.read(budget.remaining_bytes + 1)
            budget.reserve(size=len(raw))
            filename = Path(name).stem
            if not filename.lower().endswith(".tar"):
                _validate_name(filename)
                budget.reserve(entries=1)
                return [ArchiveEntry(0, filename, len(raw), raw if selected(0, filename) else None)]
            suffix = ".tar"
        if suffix == ".tar":
            with tarfile.TarFile(fileobj=BytesIO(raw), mode="r", stream=True) as package:
                for entry in package:
                    budget.reserve(entries=1)
                    if entry.isdir() and entry.name == ".":
                        continue
                    _validate_name(entry.name)
                    if entry.isdir():
                        continue
                    if not entry.isfile() or entry.issparse():
                        raise FileReadError("Unsupported TAR entry type")
                    if entry.size < 0 or entry.offset_data + entry.size > len(raw):
                        raise FileReadError("Invalid TAR length")
                    index = len(files)
                    payload = None
                    if selected(index, entry.name):
                        budget.reserve(size=entry.size)
                        member = package.extractfile(entry)
                        if member is None:
                            raise FileReadError("Unreadable TAR entry")
                        with member:
                            payload = member.read(entry.size + 1)
                        if len(payload) != entry.size:
                            raise FileReadError("TAR length mismatch")
                    files.append(ArchiveEntry(index, entry.name, entry.size, payload))
            return files
        if suffix != ".zip":
            raise FileReadError(f"Unsupported archive format: {suffix}")
        return _zip_entries(raw, budget, selected)
    except (
        BadZipFile,
        ZlibError,
        EOFError,
        NotImplementedError,
        tarfile.TarError,
        gzip.BadGzipFile,
        UnicodeError,
        OverflowError,
    ) as exc:
        raise FileReadError(f"Invalid or unsupported {suffix} archive") from exc


def _zip_entries(
    raw: bytes, budget: ArchiveBudget, selected: Callable[[int, str], bool]
) -> list[ArchiveEntry]:
    files: list[ArchiveEntry] = []
    with ZipFile(BytesIO(raw)) as archive:
        infos = archive.infolist()
        budget.reserve(entries=len(infos))
        for info in infos:
            _validate(info)
            if info.is_dir():
                continue
            index = len(files)
            content = None
            error = _member_error(info)
            if not error and selected(index, info.filename):
                budget.reserve(size=info.file_size)
                try:
                    with archive.open(info) as member:
                        content = member.read(info.file_size + 1)
                    if len(content) != info.file_size:
                        content = None
                        error = "ZIP length mismatch"
                except (BadZipFile, ZlibError, EOFError, NotImplementedError, UnicodeError):
                    error = "Damaged ZIP entry"
            files.append(ArchiveEntry(index, info.filename, info.file_size, content, error))
    return files


def office_package(raw: bytes, limits: ArchiveBudget) -> dict[str, bytes]:
    """Validate the package and read only the Word parts used for extraction."""
    if len(raw) > _MAX_BYTES:
        raise FileReadError("Office package exceeds input limit")
    try:
        entries = _zip_entries(raw, limits, lambda _, name: name.startswith("word/"))
    except (
        BadZipFile,
        ZlibError,
        EOFError,
        NotImplementedError,
        UnicodeError,
        OverflowError,
    ) as exc:
        raise FileReadError("Invalid Office package") from exc
    for entry in entries:
        if entry.error:
            raise FileReadError(entry.error)
    if len({entry.name for entry in entries}) != len(entries):
        raise FileReadError("Ambiguous Office package")
    return {entry.name: entry.content for entry in entries if entry.content is not None}
