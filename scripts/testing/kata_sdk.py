"""Install a complete local ARM64 SDK before the test stack resets shared state."""

import hashlib
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from core.capabilities.runner_cache import ensure_sandbox_cache
from scripts.dev.sandbox_sdk import ALIASES

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs/research/sandbox"
DEFAULT_KIT = ROOT / ".sandbox-cache/rust-kit"
_MANIFEST = "sdk-arm64.sha256"
_BASES = "environments.sha256"


def _entries(manifest: Path, prefixes: tuple[str, ...] = ("sdk/",)) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in manifest.read_text().splitlines():
        digest, name = line.split("  ")
        if (
            len(digest) != 64
            or name in entries
            or not name.startswith(prefixes)
            or str(Path(name)) != name
            or ".." in Path(name).parts
        ):
            raise ValueError(f"Invalid SDK entry in {manifest}: {name}")
        entries[name] = digest
    if not entries:
        raise ValueError(f"Empty SDK manifest {manifest}")
    return entries


def _hash(path: Path) -> str:
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


@dataclass(frozen=True)
class _Layer:
    # A single immutable file can appear in both catalogs under different names.
    path: Path = field(compare=False)
    device: int
    inode: int
    size: int
    ctime_ns: int
    mtime_ns: int


@lru_cache(maxsize=256)
def _file_digest(layer: _Layer) -> str:
    return _hash(layer.path)


def _checksums(kit: Path, paths: dict[str, str]) -> dict[str, str]:
    def checksum(name: str) -> str:
        path = kit / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing Sandbox SDK file {path}")
        stat = path.stat()
        return _file_digest(
            _Layer(path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_ctime_ns, stat.st_mtime_ns)
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(zip(paths, pool.map(checksum, paths), strict=True))


def _check(
    kit: Path,
    expected: dict[str, str],
    required: dict[str, str],
    *,
    aliases: dict[str, str] | None = None,
) -> None:
    if expected.keys() != required.keys():
        raise ValueError(f"SDK inventory mismatch at {kit}")
    if aliases:
        for name, target in aliases.items():
            alias = kit / "sdk" / name
            if not alias.is_symlink() or alias.readlink() != Path(target):
                raise ValueError(f"Expected {alias} -> {target}")
    for name, digest in _checksums(kit, expected).items():
        pinned = name.startswith("notices/") or name.endswith("/task-arm64")
        if digest != expected[name] or (pinned and digest != required[name]):
            raise ValueError(f"Unexpected Sandbox digest for {kit / name}")


def verify(kit: Path, manifest: Path) -> None:
    _check(kit, _entries(manifest), _entries(DOCS / _MANIFEST), aliases=ALIASES)


def _base_inventory() -> dict[str, str]:
    # The archival base list predates Java, Rust, Ruby and the generic runner.
    required = _entries(DOCS / _BASES, ("environments/", "notices/"))
    for name, digest in _entries(DOCS / _MANIFEST).items():
        required.setdefault(name.replace("sdk/", "environments/", 1), digest)
    return required


def _verify_release(kit: Path) -> None:
    verify(kit, kit / _MANIFEST)
    _check(kit, _entries(kit / _BASES, ("environments/", "notices/")), _base_inventory())


def _revision(source: Path = ROOT / "apps/sandbox") -> str:
    files = [
        ROOT / "scripts/dev/sandbox_cargo.py",
        ROOT / "scripts/dev/sandbox_arm64.py",
        ROOT / "scripts/dev/sandbox_sdk.py",
        ROOT / "deploy/sandbox/pack.py",
        ROOT / "sdk/sandbox/linnex.py",
        DOCS / _MANIFEST,
        DOCS / _BASES,
        Path(__file__),
        DOCS / "toolchains/roslyn/Compiler.cs",
        source / "rust-toolchain.toml",
        source / "Cargo.lock",
        source / "Cargo.toml",
        source / "guest/Cargo.toml",
        source / "protocol/Cargo.toml",
        source / "src/release.rs",
        source / "src/store.rs",
        # Templates and recipes are compiled into the server by sdk.rs.
        # Only these files are consumed when packaging the guest layers.
        *(source / "sdk" / name for name in (
            "launcher.cs", "launcher.csproj", "package.json", "package-lock.json",
            "requirements.txt", "python-linux-arm64.txt",
        )),
        *sorted((source / "guest/src").rglob("*.rs")),
        *sorted((source / "protocol/src").rglob("*.rs")),
    ]
    return hashlib.sha256("".join(_hash(p) for p in files if p.is_file()).encode()).hexdigest()


def _publish(kit: Path, release: Path) -> None:
    """Switch only after verification. Keep any imported directory for rollback."""
    kit.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=kit) as staging:
        for name in ("environments", "notices", "sdk"):
            link = Path(staging) / name
            link.symlink_to(release / name, target_is_directory=True)
            current = kit / name
            if current.exists() and not current.is_symlink():
                _ = current.rename(kit / f"{name}.previous-{uuid4().hex}")
            _ = link.replace(current)


def seal(release: Path) -> None:
    sdk_layers: dict[str, Path] = {}
    for name, inventory in ((_MANIFEST, _entries(DOCS / _MANIFEST)), (_BASES, _base_inventory())):
        sums = _checksums(release, inventory)
        # Immutable runtime and compiler layers shared by both catalogs occupy one file.
        for path, digest in sums.items():
            file = release / path
            if file.suffix != ".tar":
                continue
            original = sdk_layers.setdefault(digest, file)
            if not file.samefile(original):
                file.unlink()
                file.hardlink_to(original)
        _ = (release / name).write_text(
            "".join(f"{digest}  {path}\n" for path, digest in sums.items())
        )
    _verify_release(release)


def prepare(kit: Path) -> None:
    """Explicit kits are immutable. Managed builds survive a project cache cleanup."""
    cache = Path.home() / ".cache/agent-lab/kata-arm64"
    if "LINNEX_KATA_KIT" in os.environ:
        source = (kit / "sdk").resolve().parent
        verify(kit, (source if source.parent == cache else DOCS) / _MANIFEST)
        return
    version = cache / _revision()

    def ready() -> bool:
        sdk = kit / "sdk"
        if not sdk.is_dir():
            return False
        try:
            if sdk.is_symlink() and sdk.resolve().parent.parent == cache:
                if any(
                    (kit / name).resolve() != version / name
                    for name in ("sdk", "environments", "notices")
                ):
                    return False
                _verify_release(version)
            else:
                verify(kit, DOCS / _MANIFEST)
        except OSError, ValueError:
            return False
        return True

    def install() -> None:
        from scripts.dev.sandbox_arm64 import build

        cache.mkdir(parents=True, exist_ok=True)
        try:
            _verify_release(version)
        except OSError, ValueError:
            with tempfile.TemporaryDirectory(dir=cache) as workspace:
                staged = Path(workspace) / "release"
                staged.mkdir()
                build(staged)
                seal(staged)
                if version.exists():
                    _ = version.rename(cache / f"invalid-{uuid4().hex}")
                _ = staged.rename(version)
        _publish(kit, version)

    ensure_sandbox_cache(cache / "build", ready, install)
