"""Публикация, холодное чтение и проверка локальных слоёв OCI."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from core.context.context import require_active_company, require_context, reset_context, set_context
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.sandbox.build import BuildEnvironment, Environment, ProgramBuild
from core.sandbox.program import ProgramStore
from core.sandbox.registry import SandboxProgram
from tests.fixtures.ai_provider_defaults import make_test_company


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _add(stream: tarfile.TarFile, name: str, raw: bytes) -> None:
    header = tarfile.TarInfo(name)
    header.size = len(raw)
    stream.addfile(header, io.BytesIO(raw))


def _program(path: Path, *, omit_layer: bool = False, invalid_root: bool = False) -> str:
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w") as layer:
        _add(layer, "src/main.php", b'<?php echo json_encode(["text"=>"ok"]);')
    raw = content.getvalue()
    config = json.dumps({
        "os": "linux",
        "architecture": "arm64",
        "rootfs": {"type": "layers", "diff_ids": [_digest(b"" if invalid_root else raw)]},
    }).encode()
    manifest = json.dumps({
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            "digest": _digest(config),
            "size": len(config),
        },
        "layers": [{
            "mediaType": "application/vnd.oci.image.layer.v1.tar",
            "digest": _digest(raw),
            "size": len(raw),
        }],
    }).encode()
    index = json.dumps({
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [{
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "digest": _digest(manifest),
            "size": len(manifest),
        }],
    }).encode()
    with tarfile.open(path, "w") as archive:
        _add(archive, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        _add(archive, "index.json", index)
        for blob in [config, manifest] if omit_layer else [raw, config, manifest]:
            _add(archive, "blobs/sha256/" + hashlib.sha256(blob).hexdigest(), blob)
    return _digest(manifest)


def test_concurrent_publication_and_offline_restore(tmp_path: Path) -> None:
    image = tmp_path / "source.tar"
    digest = _program(image)
    root = tmp_path / "store"
    store = ProgramStore(root, company_id="first", max_bytes=1 << 20)

    def publish(_: int) -> str:
        return store.publish(image, digest=digest, architecture="arm64")

    with ThreadPoolExecutor(max_workers=4) as workers:
        assert list(workers.map(publish, range(8))) == [digest] * 8
    assert len(list(root.glob("*/blobs/sha256/*"))) == 3
    image.unlink()
    output = tmp_path / "cold.tar"
    cold = ProgramStore(root, company_id="first", max_bytes=1 << 20)
    cold.export(digest, output, architecture="arm64")
    second = ProgramStore(root, company_id="second", max_bytes=1 << 20)
    with pytest.raises(ValueError, match="unpublished"):
        second.export(digest, tmp_path / "other.tar", architecture="arm64")
    assert second.publish(output, digest=digest, architecture="arm64") == digest
    with pytest.raises(ValueError, match="expected linux/amd64"):
        cold.export(digest, output, architecture="amd64")


@pytest.mark.parametrize("defect", ["missing", "platform", "rootfs", "digest", "path", "duplicate"])
def test_invalid_archive_cannot_be_published(tmp_path: Path, defect: str) -> None:
    image = tmp_path / "source.tar"
    digest = _program(image, omit_layer=defect == "missing", invalid_root=defect == "rootfs")
    if defect in {"path", "duplicate"}:
        with tarfile.open(image, "a") as archive:
            _add(archive, "../outside" if defect == "path" else "index.json", b"invalid")
    store = ProgramStore(tmp_path / "store", company_id="first", max_bytes=1 << 20)
    with pytest.raises(ValueError):
        _ = store.publish(
            image,
            digest=_digest(b"wrong") if defect == "digest" else digest,
            architecture="amd64" if defect == "platform" else "arm64",
        )
    with pytest.raises(ValueError, match="unpublished"):
        store.export(digest, tmp_path / "out.tar", architecture="arm64")
    assert not (tmp_path / "outside").exists()


def test_corruption_after_publication_preserves_last_export(tmp_path: Path) -> None:
    image = tmp_path / "source.tar"
    digest = _program(image)
    root = tmp_path / "store"
    store = ProgramStore(root, company_id="first", max_bytes=1 << 20)
    assert store.publish(image, digest=digest, architecture="arm64") == digest
    output = tmp_path / "published.tar"
    store.export(digest, output, architecture="arm64")
    before = output.read_bytes()
    layer = max(root.glob("*/blobs/sha256/*"), key=lambda path: path.stat().st_size)
    _ = layer.write_bytes(b"x" * layer.stat().st_size)
    with pytest.raises(ValueError, match="invalid OCI digest"):
        store.export(digest, output, architecture="arm64")
    assert output.read_bytes() == before


def test_company_image_budget_counts_shared_layers_once(tmp_path: Path) -> None:
    image = tmp_path / "base.tar"
    base = _program(image)
    root = tmp_path / "data"
    store = ProgramStore(root, company_id="lab", max_bytes=1 << 20)
    assert store.publish(image, digest=base, architecture="arm64") == base
    programs = {
        store.compose(
            base_digest=base, architecture="arm64", files={"data": text},
            executables=frozenset(), argv=["cat", "data"],
        )
        for text in (b"one", b"two")
    }
    assert len(programs) == 2
    unique_bytes = sum(path.stat().st_size for path in root.glob("*/blobs/sha256/*"))
    assert unique_bytes < sum(store.image_bytes(digest, architecture="arm64") for digest in programs)
    store.check_budget(programs | {base}, unique_bytes)
    with pytest.raises(ValueError, match="company image budget"):
        store.check_budget(programs | {base}, unique_bytes - 1)
    with pytest.raises(ValueError, match="unpublished"):
        store.check_budget({_digest(b"unknown")}, unique_bytes)


def test_program_layer_is_deterministic_and_independent_of_checkout(tmp_path: Path) -> None:
    image = tmp_path / "base.tar"
    base = _program(image)
    store = ProgramStore(tmp_path / "data", company_id="lab", max_bytes=1 << 20)
    assert store.publish(image, digest=base, architecture="arm64") == base
    image.unlink()
    files = {"project/run": b"#!/bin/sh\ncat data.txt\n", "data.txt": b"hello"}

    def compose(tree: dict[str, bytes], command: str) -> str:
        return store.compose(
            base_digest=base, architecture="arm64", files=tree,
            executables=frozenset({"project/run"}), argv=[command],
        )

    digest = compose(files, "./project/run")
    assert digest == compose(dict(reversed(files.items())), "./project/run")
    assert digest != compose(files, "/bin/true")
    assert digest != compose({**files, "data.txt": b"changed"}, "./project/run")
    archive = tmp_path / "program.tar"
    store.export(digest, archive, architecture="arm64")
    assert store.publish(archive, digest=digest, architecture="arm64") == digest
    for path in ("../outside", "/outside", ".wh.foo", "project/run/nested", "a//b", "./a"):
        with pytest.raises(ValueError, match="invalid program file path"):
            _ = compose({**files, path: b""}, "run")


def test_build_compiler_and_project_do_not_enter_runtime(tmp_path: Path) -> None:
    archive = tmp_path / "base.tar"
    store = ProgramStore(tmp_path / "store", company_id="first", max_bytes=1 << 20)
    digest = store.publish(archive, digest=_program(archive), architecture="arm64")
    environment = BuildEnvironment(
        architecture="arm64",
        builder=Environment(digest=digest, packages=frozenset({"make"})),
        runtime=Environment(digest=digest, packages=frozenset({"libstdc++6"})),
        shim_digest=_digest(b"shim"),
    )
    files = {
        "main.c": b"build-only-source",
        "sandbox.toml": b"""
language = "generic"
[build]
apt = ["make"]
steps = [["make", "bin/report"]]
outputs = ["bin/report"]
[runtime]
apt = ["libstdc++6"]
[invoke]
kind = "cli"
argv = ["./bin/report"]
input = "stdin_json"
output = "json"
""",
    }
    job = ProgramBuild(store, environment, shim=b"shim", files=files)
    files["main.c"] = b"changed"
    builder = job.prepare()
    assert builder
    store.export(builder, tmp_path / "builder.tar", architecture="arm64")
    data = (tmp_path / "builder.tar").read_bytes()
    assert b"build-only-source" in data and b"changed" not in data
    for invalid in (
        None,
        b'{"files":{"other":"b2s="},"executables":[]}',
        b'{"files":{"bin/report":"?"},"executables":[]}',
        b'{"files":{"bin/report":"b2s="},"executables":["other"]}',
    ):
        with pytest.raises(ValueError):
            _ = job.assemble(invalid)
    program = job.assemble(b'{"files":{"bin/report":"b2s="},"executables":["bin/report"]}')
    assert program != builder
    store.export(program, tmp_path / "runtime.tar", architecture="arm64")
    data = (tmp_path / "runtime.tar").read_bytes()
    assert b"build-only-source" not in data and b"src/main.c" not in data
    assert b"src/bin/report" in data and b"stdin_json" in data
    assert b"src/.linnex-shim" in data
    with pytest.raises(ValueError, match="shim digest"):
        _ = ProgramBuild(store, environment, shim=b"different", files=files)
    with pytest.raises(ValueError, match="reserved"):
        _ = ProgramBuild(store, environment, shim=b"shim", files={**files, ".linnex-shim": b""})
    with pytest.raises(ValueError, match="platform SDK launcher"):
        _ = ProgramBuild(store, environment, shim=b"shim", files={
            "sandbox.toml": b'[invoke]\nkind="cli"\nargv=["app"]\ninput="stdin_json"\nbootstrap=true\n',
        })
    environment.runtime.packages = frozenset()
    with pytest.raises(ValueError, match="unresolved"):
        _ = ProgramBuild(store, environment, shim=b"shim", files=files)


def test_cli_source_has_no_implicit_build_command(tmp_path: Path) -> None:
    archive = tmp_path / "base.tar"
    store = ProgramStore(tmp_path / "store", company_id="first", max_bytes=1 << 20)
    digest = store.publish(archive, digest=_program(archive), architecture="arm64")
    environment = BuildEnvironment(
        architecture="arm64", runtime=Environment(digest=digest, packages=frozenset()),
        shim_digest=_digest(b"shim"),
    )
    files = {
        "main.php": b"<?php echo 'hello';",
        "sandbox.toml": b'[invoke]\nkind="cli"\nargv=["php", "main.php"]\noutput="text"\n',
    }
    job = ProgramBuild(store, environment, shim=b"shim", files=files)
    assert job.prepare() is None
    with pytest.raises(ValueError, match="unexpected"):
        _ = job.assemble(b"{}")
    published = job.assemble(None)
    assert published == ProgramBuild(store, environment, shim=b"shim", files=files).assemble(None)
    store.export(published, tmp_path / "php.tar", architecture="arm64")
    assert b"src/main.php" in (tmp_path / "php.tar").read_bytes()


@pytest.mark.asyncio
async def test_publication_is_immutable_and_scoped_to_the_active_company(
    tmp_path: Path, unique_id: str,
) -> None:
    """Повторная публикация из независимых задач закрепляет один неизменяемый выпуск."""
    archive = tmp_path / "base.tar"
    owner = require_active_company().company_id
    store = ProgramStore(tmp_path, company_id=owner, max_bytes=1 << 20)
    digest = store.publish(archive, digest=_program(archive), architecture="arm64")
    env = BuildEnvironment(
        architecture="arm64", runtime=Environment(digest=digest, packages=frozenset()),
        shim_digest=_digest(b"shim"),
    )
    files = {
        "source.txt": unique_id.encode(),
        "sandbox.toml": b'[invoke]\nkind="cli"\nargv=["cat","source.txt"]\noutput="text"\n',
    }
    job = ProgramBuild(store, env, shim=b"shim", files=files)
    program_id = SandboxProgram.identity(job.build_key)
    try:
        candidate = job.publication(job.assemble(None))
        results = await asyncio.gather(*(
            SandboxProgram.ensure_publication(candidate.model_copy()) for _ in range(4)
        ))
        program = await SandboxProgram.require_published(program_id)
        assert all(row.program_id == program_id for row in results)
        assert program.company_id == owner
        assert program.manifest_digest == job.assemble(None)
        assert program.image_bytes == store.image_bytes(program.manifest_digest, architecture="arm64")
        assert program.build_key == ProgramBuild(
            store, env, shim=b"shim", files=dict(reversed(files.items()))
        ).build_key
        changed = ProgramBuild(store, env, shim=b"shim", files={**files, "source.txt": b"other"})
        assert changed.build_key != program.build_key
        with pytest.raises(PlatformConflictError):
            _ = await SandboxProgram.ensure_publication(
                program.model_copy(update={"manifest_digest": changed.assemble(None)})
            )
        with pytest.raises(ValueError, match="immutable"):
            _ = await program.save()
        other = make_test_company(company_id=f"other_{unique_id}", name="Other")
        token = set_context(require_context().model_copy(update={"active_company": other}))
        try:
            assert SandboxProgram.identity(job.build_key) != program_id
            with pytest.raises(PlatformNotFoundError):
                _ = await SandboxProgram.require_published(program_id)
            with pytest.raises(ValueError, match="another company"):
                _ = job.publication(program.manifest_digest)
        finally:
            reset_context(token)
        saved = await SandboxProgram.require_published(program_id)
        assert saved.manifest_digest == program.manifest_digest
    finally:
        _ = await SandboxProgram.delete_by_id(program_id)
