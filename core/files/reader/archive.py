"""Bounded archive directories. Entry names are display labels, never filesystem paths."""

from __future__ import annotations

import fnmatch
import gzip
import stat
import tarfile
import warnings
from collections.abc import Callable, Generator, Iterable
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PureWindowsPath
from typing import Protocol
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo
from zlib import error as ZlibError

from core.files.reader.exceptions import FileReadError
from core.imports import lazy_module, module_sdk

_MAX_BYTES = 64 * 1024 * 1024
_MAX_ENTRIES = 4096


@dataclass
class ArchiveBudget:
    remaining_bytes: int = _MAX_BYTES
    remaining_entries: int = _MAX_ENTRIES

    @contextmanager
    def window(self, byte_limit: int | None) -> Generator[ArchiveBudget]:
        """Limit this cursor to its remaining allowance and debit actual usage to the request."""
        allowed = self.remaining_bytes if byte_limit is None else min(byte_limit, self.remaining_bytes)
        part = ArchiveBudget(remaining_bytes=allowed, remaining_entries=self.remaining_entries)
        try:
            yield part
        finally:
            self.reserve(
                entries=self.remaining_entries - part.remaining_entries,
                size=allowed - part.remaining_bytes,
            )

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


def entry_index(anchor: str) -> int:
    if not anchor.startswith("entry-") or not anchor[6:].isdecimal():
        raise FileReadError("Unknown archive entry")
    index = int(anchor[6:])
    if anchor != f"entry-{index}":
        raise FileReadError("Non-canonical archive entry")
    return index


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


def _office_part(raw: bytes, path: str, limit: int) -> ElementTree.Element:
    try:
        with ZipFile(BytesIO(raw)) as archive:
            indexes = [entry for entry in archive.infolist() if entry.filename == path]
            if len(indexes) != 1:
                raise FileReadError("Missing or ambiguous Office index")
            entry = indexes[0]
            _validate(entry)
            if error := _member_error(entry):
                raise FileReadError(error)
            if entry.file_size > limit:
                raise FileReadError("Office index exceeds limit")
            return office_xml(archive.read(entry))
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


def opendocument_units(raw: bytes, suffix: str) -> list[ElementTree.Element]:
    root = _office_part(raw, "content.xml", _MAX_BYTES)
    selector = {
        ".ods": "{*}spreadsheet/{*}table",
        ".odp": "{*}presentation/{*}page",
        ".odt": "{*}text",
    }[suffix]
    units = root.findall("{*}body/" + selector)
    if not units or len(units) > _MAX_ENTRIES:
        raise FileReadError("Missing or excessive OpenDocument units")
    return units


def office_units(raw: bytes, suffix: str) -> list[str]:
    """Ordered sheet/slide index, including empty units."""
    if suffix == ".xlsx":
        path, selector, key = "xl/workbook.xml", "{*}sheets/{*}sheet", "name"
    elif suffix == ".pptx":
        path, selector, key = "ppt/presentation.xml", "{*}sldIdLst/{*}sldId", "id"
    else:
        raise FileReadError("Unsupported Office index")
    root = _office_part(raw, path, 4 * 1024 * 1024)
    units = [item.get(key, "") for item in root.findall(selector)]
    if len(units) != len(set(units)) or "" in units:
        raise FileReadError("Ambiguous Office page identifiers")
    return units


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
        if suffix in {".7z", ".rar"}:
            return _packed_entries(raw, suffix, budget, selected)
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


class _PackedMember(Protocol):
    pathname: str | bytes | None
    size: int | None
    isdir: bool
    isreg: bool
    linkpath: str | bytes | None

    def get_blocks(self) -> Iterable[bytes]: ...


class _Libarchive(Protocol):
    ArchiveError: type[Exception]

    def memory_reader(
        self, buf: bytes, *, format_name: str, filter_name: str
    ) -> AbstractContextManager[Iterable[_PackedMember]]: ...


_libarchive = module_sdk(lazy_module("libarchive"), _Libarchive)


def _packed_entries(
    raw: bytes, suffix: str, budget: ArchiveBudget, selected: Callable[[int, str], bool]
) -> list[ArchiveEntry]:
    """Read 7z/RAR in memory. A solid archive may decode preceding members on seek."""
    fmt = "7zip" if suffix == ".7z" else "rar5" if raw.startswith(b"Rar!\x1a\x07\x01") else "rar"
    files: list[ArchiveEntry] = []
    remaining = _MAX_BYTES
    try:
        with _libarchive.memory_reader(raw, format_name=fmt, filter_name="none") as package:
            for item in package:
                budget.reserve(entries=1)
                name = item.pathname
                if not isinstance(name, str) or item.linkpath is not None:
                    raise FileReadError("Invalid archive name or link")
                _validate_name(name)
                if item.isdir:
                    continue
                size = item.size
                if not item.isreg or size is None or size < 0:
                    raise FileReadError("Invalid archive member")
                remaining -= size
                if remaining < 0:
                    raise FileReadError("Archive exceeds expansion limit")
                index = len(files)
                payload = None
                if selected(index, name):
                    budget.reserve(size=size)
                    data = bytearray()
                    for block in item.get_blocks():
                        if len(data) + len(block) > size:
                            raise FileReadError("Invalid archive length")
                        data.extend(block)
                    if len(data) != size:
                        raise FileReadError("Truncated archive member")
                    payload = bytes(data)
                files.append(ArchiveEntry(index, name, size, payload))
    except (_libarchive.ArchiveError, ValueError) as exc:
        raise FileReadError(f"Invalid or unsupported {suffix} archive") from exc
    return files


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


def replace_zip_entry(
    raw: bytes, name: str, path: list[str], data: bytes, source_name: str, limits: ArchiveBudget
) -> bytes:
    """Rewrite only the selected branch. Never extract paths onto the host filesystem."""
    if not path or Path(name).suffix.lower() != ".zip":
        raise FileReadError("Only ZIP archives support member replacement")
    selected = entry_index(path[0])
    entries = read_archive(raw, limits, name=name, expand=limits.remaining_entries)
    if selected >= len(entries):
        raise FileReadError("Unknown archive entry")
    target = entries[selected]
    if target.content is None:
        raise FileReadError(target.error or "Unreadable archive entry")
    if len(path) > 1:
        data = replace_zip_entry(target.content, target.name, path[1:], data, source_name, limits)
    elif Path(source_name).suffix.lower() != Path(target.name).suffix.lower():
        raise FileReadError("Replacement extension must match the selected member")

    buffer = BytesIO()
    with ZipFile(BytesIO(raw)) as source, ZipFile(buffer, "w") as output:
        output.comment = source.comment
        members = iter(entries)
        for info in source.infolist():
            content = b""
            if not info.is_dir():
                member = next(members)
                if member.error or member.content is None:
                    raise FileReadError(member.error or "Unreadable archive entry")
                content = data if member.index == selected else member.content
                if member.index == selected:
                    info.compress_type = ZIP_STORED
            if buffer.tell() + len(content) > _MAX_BYTES:
                raise FileReadError("Archive exceeds output limit")
            # Preserve duplicate names in original order. The selection is by index.
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
                output.writestr(info, content)
            _validate(info)
    if buffer.tell() > _MAX_BYTES:
        raise FileReadError("Archive exceeds output limit")
    return buffer.getvalue()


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
