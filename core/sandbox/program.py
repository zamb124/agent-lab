"""Автономное хранение OCI-программ. Входом служит проверенный выпуск платформы."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, BinaryIO, Literal

from pydantic import BaseModel, Field

from core.models.base import StrictBaseModel
from core.types import JsonObject, parse_json_object, require_json_object

type Architecture = Literal["amd64", "arm64"]
type Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]

_METADATA_LIMIT = 4 * 1024 * 1024
_BLOB_PATH = re.compile(r"blobs/sha256/([0-9a-f]{64})")


class _Descriptor(StrictBaseModel):
    digest: Digest
    size: int = Field(gt=0, strict=True)


class _Layer(_Descriptor):
    mediaType: Literal["application/vnd.oci.image.layer.v1.tar"]


class _Configuration(_Descriptor):
    mediaType: Literal["application/vnd.oci.image.config.v1+json"]


class _Manifest(StrictBaseModel):
    schemaVersion: Literal[2]
    mediaType: Literal["application/vnd.oci.image.manifest.v1+json"]
    config: _Configuration
    layers: list[_Layer] = Field(min_length=1, max_length=128)


class _RootFS(StrictBaseModel):
    type: Literal["layers"]
    diff_ids: list[Digest]


class _Image(BaseModel):
    """Поля конфигурации OCI, определяющие платформу и неизменяемую ФС."""

    architecture: Architecture
    os: Literal["linux"]
    rootfs: _RootFS


class _ManifestRef(_Descriptor):
    mediaType: Literal["application/vnd.oci.image.manifest.v1+json"]
    annotations: dict[str, str] = Field(default_factory=dict)


class _Index(StrictBaseModel):
    schemaVersion: Literal[2]
    mediaType: Literal["application/vnd.oci.image.index.v1+json"]
    manifests: list[_ManifestRef] = Field(min_length=1, max_length=1)


class _Layout(StrictBaseModel):
    imageLayoutVersion: Literal["1.0.0"]


def _blob(root: Path, digest: str) -> Path:
    if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None:
        raise ValueError("invalid program digest")
    return root / "blobs" / "sha256" / digest.removeprefix("sha256:")


def _verify(path: Path, descriptor: _Descriptor) -> None:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing OCI blob {descriptor.digest}")
    if path.stat().st_size != descriptor.size:
        raise ValueError(f"invalid OCI size {descriptor.digest}")
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if descriptor.digest != f"sha256:{actual}":
        raise ValueError(f"invalid OCI digest {descriptor.digest}")


def _metadata(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _METADATA_LIMIT:
        raise ValueError(f"missing or oversized OCI metadata {path.name}")
    return path.read_bytes()


def _closure(root: Path, ref: _ManifestRef, architecture: Architecture) -> list[_Descriptor]:
    manifest_path = _blob(root, ref.digest)
    _verify(manifest_path, ref)
    manifest = _Manifest.model_validate_json(_metadata(manifest_path))
    config = _blob(root, manifest.config.digest)
    _verify(config, manifest.config)
    image = _Image.model_validate_json(_metadata(config))
    if image.architecture != architecture:
        raise ValueError(f"expected linux/{architecture}, got linux/{image.architecture}")
    if image.rootfs.diff_ids != [layer.digest for layer in manifest.layers]:
        raise ValueError("image rootfs does not match ordered uncompressed layers")
    for layer in manifest.layers:
        _verify(_blob(root, layer.digest), layer)
    return [ref, manifest.config, *manifest.layers]


def _read_archive(archive: Path, directory: Path, max_bytes: int) -> _ManifestRef:
    if archive.stat().st_size > max_bytes:
        raise ValueError("program archive exceeds byte limit")
    (directory / "blobs" / "sha256").mkdir(parents=True)
    with tarfile.open(archive, "r:") as stream:
        for position, entry in enumerate(stream):
            if position >= 256:
                raise ValueError("too many OCI entries")
            if entry.isdir() and entry.name in {"blobs", "blobs/sha256"}:
                continue
            if not entry.isfile() or entry.issparse():
                raise ValueError(f"invalid OCI member {entry.name!r}")
            if entry.name in {"repositories", "manifest.json"}:
                continue
            if entry.name not in {"index.json", "oci-layout"} and not _BLOB_PATH.fullmatch(entry.name):
                raise ValueError(f"invalid OCI path {entry.name!r}")
            member = stream.extractfile(entry)
            if member is None:
                raise ValueError(f"missing OCI entry {entry.name}")
            path = directory / entry.name
            if path.exists():
                raise ValueError(f"duplicate OCI entry {entry.name}")
            with member, path.open("xb") as dest:
                shutil.copyfileobj(member, dest, 1024 * 1024)
    _ = _Layout.model_validate_json(_metadata(directory / "oci-layout"))
    index = _Index.model_validate_json(_metadata(directory / "index.json"))
    return index.manifests[0]


def _link(source: Path, target: Path, descriptor: _Descriptor) -> None:
    try:
        os.link(source, target)
    except FileExistsError:
        _verify(target, descriptor)


def _add_entry(
    stream: tarfile.TarFile, name: str, source: BinaryIO, size: int, *, mode: int = 0o644
) -> None:
    header = tarfile.TarInfo(name)
    header.mode = mode
    header.size = size
    stream.addfile(header, source)


@contextmanager
def _atomic_archive(destination: Path) -> Generator[BinaryIO]:
    with tempfile.TemporaryDirectory(dir=destination.parent) as parent:
        temporary = Path(parent) / "image.tar"
        with temporary.open("xb") as output:
            yield output
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)


def program_scope(company_id: str) -> str:
    """Общее пространство артефактов и заданий одной компании."""
    if not company_id.strip():
        raise ValueError("missing company")
    return hashlib.sha256(company_id.encode()).hexdigest()


class ProgramStore:
    """Содержимое изолировано по владельцу. Последняя атомарная ссылка закрепляет выпуск."""

    def __init__(self, root: Path, *, company_id: str, max_bytes: int) -> None:
        if max_bytes <= 0:
            raise ValueError("company and positive image limit required")
        self._root: Path = root / program_scope(company_id)
        self._max_bytes: int = max_bytes

    @property
    def scope(self) -> str:
        """Идентификатор пространства программ на узле и в хранилище."""
        return self._root.name

    def image_bytes(self, digest: str, *, architecture: Architecture) -> int:
        """Сумма неповторяющихся объектов проверенного графа публикации."""
        closure = _closure(self._root, self._published(digest), architecture)
        return sum({entry.digest: entry.size for entry in closure}.values())

    def check_budget(self, digests: set[str], budget: int) -> None:
        """Общие слои закреплённых образов компании занимают место ровно один раз."""
        sizes: dict[str, int] = {}
        for digest in digests:
            ref = self._published(digest)
            manifest = _Manifest.model_validate_json(_metadata(_blob(self._root, digest)))
            for entry in (ref, manifest.config, *manifest.layers):
                sizes[entry.digest] = entry.size
        if sum(sizes.values()) > budget:
            raise ValueError(f"company image budget {budget} exceeded")

    def ensure_base(self, archive: Path, *, digest: str, architecture: Architecture) -> None:
        """Комплект импортируется один раз. Сборка сверяет полный граф перед использованием."""
        pin = self._root / "published" / _blob(self._root, digest).name
        if pin.exists():
            _ = self._published(digest)
            return
        _ = self.publish(archive, digest=digest, architecture=architecture)

    def publish(self, archive: Path, *, digest: str, architecture: Architecture) -> str:
        """Проверяет полный граф локально до появления видимой ссылки."""
        (self._root / "blobs" / "sha256").mkdir(parents=True, exist_ok=True)
        pins = self._root / "published"
        pins.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._root) as staged:
            source = Path(staged)
            ref = _read_archive(archive, source, self._max_bytes)
            if ref.digest != digest:
                raise ValueError("unexpected program manifest")
            for item in _closure(source, ref, architecture):
                _link(_blob(source, item.digest), _blob(self._root, item.digest), item)
            manifest = _blob(self._root, ref.digest)
            _link(manifest, pins / manifest.name, ref)
        return ref.digest

    def _published(self, digest: str) -> _ManifestRef:
        manifest = _blob(self._root, digest)
        pin = self._root / "published" / manifest.name
        if not pin.is_file() or pin.is_symlink():
            raise ValueError(f"unpublished program {digest}")
        ref = _ManifestRef(
            mediaType="application/vnd.oci.image.manifest.v1+json",
            digest=digest,
            size=pin.stat().st_size,
            annotations={"org.opencontainers.image.ref.name": f"localhost/linnex/program:{manifest.name}"},
        )
        _verify(pin, ref)
        return ref

    def _store_blob(self, path: Path) -> _Descriptor:
        with path.open("rb") as raw:
            digest = "sha256:" + hashlib.file_digest(raw, "sha256").hexdigest()
        descriptor = _Descriptor(size=path.stat().st_size, digest=digest)
        _link(path, _blob(self._root, digest), descriptor)
        return descriptor

    def compose(
        self,
        *,
        base_digest: str,
        architecture: Architecture,
        files: Mapping[str, bytes],
        executables: frozenset[str],
        argv: list[str],
    ) -> str:
        """Добавляет ровно один воспроизводимый слой файлов к закреплённому окружению."""
        if not files or len(files) > 10_000 or not executables.issubset(files):
            raise ValueError("invalid program file set")
        if not argv or any(not arg.strip() or "\x00" in arg for arg in argv):
            raise ValueError("invalid program argv")
        base = self._published(base_digest)
        closure = _closure(self._root, base, architecture)
        if sum(item.size for item in closure) + sum(map(len, files.values())) > self._max_bytes:
            raise ValueError("program exceeds byte limit")
        manifest = _Manifest.model_validate_json(_metadata(_blob(self._root, base.digest)))
        config = parse_json_object(
            _metadata(_blob(self._root, manifest.config.digest)), "OCI image config"
        )
        with tempfile.TemporaryDirectory(dir=self._root) as staging:
            scratch = Path(staging)
            layer_path = scratch / "source.tar"
            with tarfile.open(layer_path, "w", format=tarfile.PAX_FORMAT) as layer:
                for name, content in sorted(files.items()):
                    parts = name.split("/")
                    if (
                        len(name.encode()) > 4096 or "\\" in name or "\x00" in name
                        or any(part in {"", ".", ".."} or part.startswith(".wh.") for part in parts)
                        or any("/".join(parts[:n]) in files for n in range(1, len(parts)))
                    ):
                        raise ValueError(f"invalid program file path {name!r}")
                    _add_entry(
                        layer, f"src/{name}", io.BytesIO(content), len(content),
                        mode=0o755 if name in executables else 0o644,
                    )
            raw = self._store_blob(layer_path)
            manifest.layers.append(_Layer(
                digest=raw.digest, size=raw.size, mediaType="application/vnd.oci.image.layer.v1.tar"
            ))
            rootfs: JsonObject = {
                "type": "layers", "diff_ids": [entry.digest for entry in manifest.layers]
            }
            config["rootfs"] = rootfs
            runtime = require_json_object(config.get("config", {}), "OCI runtime settings")
            runtime["Entrypoint"] = list(argv)
            runtime["Cmd"] = []
            runtime["WorkingDir"] = "/src"
            config["config"] = runtime
            _ = config.pop("history", None)
            config_path = scratch / "config.json"
            _ = config_path.write_bytes(
                json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            )
            updated = self._store_blob(config_path)
            manifest.config = _Configuration(
                digest=updated.digest, size=updated.size,
                mediaType="application/vnd.oci.image.config.v1+json",
            )
            manifest_path = scratch / "manifest.json"
            _ = manifest_path.write_bytes(manifest.model_dump_json().encode())
            descriptor = self._store_blob(manifest_path)
            ref = _ManifestRef(
                digest=descriptor.digest, size=descriptor.size, mediaType=manifest.mediaType
            )
            result = _closure(self._root, ref, architecture)
            if sum(item.size for item in result) > self._max_bytes:
                raise ValueError("program exceeds byte limit")
            published = _blob(self._root, ref.digest)
            _link(published, self._root / "published" / published.name, ref)
            return ref.digest

    def export(self, digest: str, destination: Path, *, architecture: Architecture) -> None:
        """Восстанавливает транспортный архив из опубликованного графа без обращения к сети."""
        ref = self._published(digest)
        closure = _closure(self._root, ref, architecture)
        index = _Index(
            schemaVersion=2, mediaType="application/vnd.oci.image.index.v1+json", manifests=[ref]
        )
        with _atomic_archive(destination) as output:
            with tarfile.open(fileobj=output, mode="w") as stream:
                layout = json.dumps({"imageLayoutVersion": "1.0.0"}).encode()
                _add_entry(stream, "oci-layout", io.BytesIO(layout), len(layout))
                raw = index.model_dump_json().encode()
                _add_entry(stream, "index.json", io.BytesIO(raw), len(raw))
                emitted: set[str] = set()
                for entry in closure:
                    if entry.digest in emitted:
                        continue
                    blob = _blob(self._root, entry.digest)
                    with blob.open("rb") as data:
                        _add_entry(stream, f"blobs/sha256/{blob.name}", data, entry.size)
                    emitted.add(entry.digest)
