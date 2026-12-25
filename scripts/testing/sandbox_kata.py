"""Локальный Linux/arm64 с KVM на Apple Silicon. Использует только локальный комплект."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import tomllib
from pathlib import Path

KATA_RUNTIME = "/opt/kata/bin/containerd-shim-kata"

_VM = "linnex-sandbox"
_ROOT = Path(__file__).resolve().parents[2]
_PROFILE = _ROOT / "deploy" / "sandbox"
_UBUNTU = "acb311a9343b123eab094ffd2bc21ba29dea96a39d40f24f0aff3feef1492a89"
_KATA = "9dd4407d4b756858fe9ce33322a605f5a932743839a8ec47108e8513dcc3aaa3"
_CTR = "31c76b73c798aab4917ffd8664df0b97e9f378ad217b1edde81cc3bff1bcf19b"
_LIMA = ("limactl", "shell", "--workdir", "/tmp", _VM)
_LOCAL = Path.home() / ".lima" / _VM
_SOCKET = _LOCAL / "worker.sock"
_CONFIG = "configuration-clh-runtime-rs.toml"
_GIC_CONFIG = "90-linnex-kvm.cfg"
_CONTROLLER = "/opt/linnex/bin/sandbox-controller"


def _node_digest(path: str) -> str:
    manifest = _ROOT / "docs/research/sandbox/kata-arm64.sha256"
    entries = [line.split()[0] for line in manifest.read_text().splitlines() if line.endswith(f"  {path}")]
    if len(entries) != 1:
        raise ValueError(f"expected one checksum for {path}")
    return entries[0]


def _verify(file: Path, expected: str) -> None:
    with file.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != expected:
            raise ValueError(f"unexpected SHA-256: {file.name}")


def _matches(file: Path, expected: str) -> bool:
    try:
        _verify(file, expected)
    except FileNotFoundError, ValueError:
        return False
    return True


def _vm(*args: str, timeout: int = 120) -> bytes:
    return subprocess.run(
        [*_LIMA, *args], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=timeout
    ).stdout


def _copy(archive: Path, *args: str) -> None:
    with archive.open("rb") as stream:
        _ = subprocess.run(
            [*_LIMA, "sudo", *args], stdin=stream, stdout=subprocess.DEVNULL,
            check=True, timeout=300,
        )


def _create(cache: Path, *, cpus: int, memory_gib: int) -> None:
    image = cache / "ubuntu.img"
    _verify(image, _UBUNTU)
    config = {
        "minimumLimaVersion": "2.0.0", "vmType": "vz", "arch": "aarch64",
        "nestedVirtualization": True, "plain": True, "cpus": cpus,
        "memory": f"{memory_gib}GiB", "disk": "28GiB", "mounts": [],
        "images": [{"location": str(image), "arch": "aarch64", "digest": f"sha256:{_UBUNTU}"}],
        "containerd": {"system": False, "user": False},
    }
    with tempfile.TemporaryDirectory() as staging:
        template = Path(staging) / "linnex.yaml"
        _ = template.write_text(json.dumps(config), encoding="utf-8")
        _ = subprocess.run(
            ["limactl", "start", "--tty=false", f"--name={_VM}", "--timeout=6m", str(template)],
            check=True, timeout=420,
        )


def _check_kvm() -> None:
    if _vm("uname", "-m").strip() != b"aarch64":
        raise RuntimeError("expected Linux/arm64")
    _ = _vm("test", "-c", "/dev/kvm")


def _extract_members(
    source: Path, target: tarfile.TarFile, members: dict[str, str]
) -> None:
    pending = dict(members)
    with tarfile.open(source, "r|*") as stream:
        for entry in stream:
            name = entry.name.removeprefix("./")
            if name not in pending:
                continue
            if not entry.isfile():
                raise ValueError(f"expected regular file {name}")
            raw = stream.extractfile(entry)
            if raw is None:
                raise ValueError(f"empty file {name}")
            with raw:
                header = tarfile.TarInfo(pending.pop(name))
                header.size = entry.size
                header.mode = entry.mode & 0o755
                target.addfile(header, raw)
            if not pending:
                return
    raise ValueError(f"missing files: {sorted(pending)}")


def _bundle(cache: Path, destination: Path) -> None:
    kata, ctr = cache / "kata-verified.tar.zst", cache / "ctr.tar.gz"
    _verify(kata, _KATA)
    _verify(ctr, _CTR)
    _verify(cache / "sandbox-controller", _node_digest(_CONTROLLER))
    share = "opt/kata/share/kata-containers"
    with tarfile.open(destination, "w") as tar:
        _extract_members(kata, tar, {
            "opt/kata/runtime-rs/bin/containerd-shim-kata-v2": KATA_RUNTIME.removeprefix("/"),
            "opt/kata/bin/cloud-hypervisor": "opt/kata/bin/cloud-hypervisor",
            "opt/kata/libexec/virtiofsd": "opt/kata/libexec/virtiofsd",
            f"{share}/vmlinux-6.18.62-211": f"{share}/vmlinux.container",
            f"{share}/kata-ubuntu-resolute.image": f"{share}/kata-containers.img",
            f"{share}/root_hash_base.txt": f"{share}/root_hash_base.txt",
            "opt/kata/VERSION": "opt/kata/VERSION",
        })
        _extract_members(ctr, tar, {
            "bin/containerd": "opt/linnex/bin/containerd",
            "bin/ctr": "opt/linnex/bin/ctr",
        })
        for file, name in (
            (cache / "sandbox-controller", _CONTROLLER.removeprefix("/")),
            (_PROFILE / _CONFIG, "etc/kata-containers/runtime-rs/configuration.toml"),
            (_PROFILE / _GIC_CONFIG, f"etc/default/grub.d/{_GIC_CONFIG}"),
            (_PROFILE / "linnex-containerd.service", "etc/systemd/system/linnex-containerd.service"),
            (_PROFILE / "containerd.toml", "etc/linnex/containerd.toml"),
            (_PROFILE / "capacity.toml", "etc/linnex/capacity.toml"),
            (_PROFILE / "linnex-worker.socket", "etc/systemd/system/linnex-worker.socket"),
            (_PROFILE / "linnex-worker.service", "etc/systemd/system/linnex-worker.service"),
        ):
            header = tarfile.TarInfo(name)
            header.size = file.stat().st_size
            header.mode = 0o755 if file.name == "sandbox-controller" else 0o644
            with file.open("rb") as reader:
                tar.addfile(header, reader)


def _install(bundle: Path) -> None:
    _check_kvm()
    _ = _vm("sudo", "test", "!", "-e", "/opt/linnex/bin/containerd")
    _copy(bundle, "tar", "-xf", "-", "-C", "/")
    _ = _vm("sudo", "update-grub")
    dropin = "/etc/systemd/system/linnex-worker.socket.d"
    _ = _vm("sudo", "mkdir", "-p", dropin)
    _ = subprocess.run(
        [*_LIMA, "sudo", "tee", f"{dropin}/lima.conf"],
        input=b"[Socket]\nSocketUser=" + _vm("id", "-un"), check=True, stdout=subprocess.DEVNULL,
    )
    _ = _vm("sudo", "systemctl", "enable", "linnex-containerd", "linnex-worker.socket")
    _ = subprocess.run(["limactl", "stop", _VM], check=True, timeout=120)
    _start_node()
    _verify_node()


def _start_node() -> None:
    _ = subprocess.run(
        ["limactl", "start", "--tty=false", "--timeout=6m", _VM], check=True, timeout=420
    )


def guest_slots(budget: int | None = None) -> int:
    """Bound task owners by physical capacity and the local nested-VM budget."""
    capacity = _PROFILE / "capacity.toml"
    with capacity.open("rb") as stream:
        slots = tomllib.load(stream)["slots"]
    if type(slots) is not int or slots < 1:
        raise ValueError(f"Invalid Sandbox capacity in {capacity}")
    return min(slots, budget) if budget is not None else slots


def local_guest_budget(profile: Path = _LOCAL / "lima.yaml") -> int | None:
    """Budget for parallel test owners on nested KVM. Physical slots stay unchanged."""
    import yaml
    from pydantic import TypeAdapter

    if not profile.is_file():
        return None
    with profile.open("rb") as stream:
        config = TypeAdapter(dict[str, object]).validate_python(yaml.safe_load(stream))
    if not config.get("nestedVirtualization"):
        return None
    cpus = config.get("cpus")
    if type(cpus) is not int or cpus < 1:
        raise ValueError(f"Invalid CPU count in {profile}")
    # Each nested guest competes with its host-side VM and filesystem work.
    # On a four-vCPU node a third simultaneous build stalls even short calls.
    # Keep room for a parent and child. Physical capacity is checked separately.
    return max(2, cpus // 2)


def _back_guests_with_huge_pages() -> None:
    """Guest RAM is shared memory. With 4 KiB pages each first touch leaves the nested
    guest for macOS, which serves these faults one at a time for all guests together."""
    _ = _vm("sudo", "sh", "-c", "echo always > /sys/kernel/mm/transparent_hugepage/shmem_enabled")


def sync_test_clock() -> None:
    """Correct suspend drift only on the dedicated Lima test node under the stack lease."""
    from core.utils.time import utcnow

    def skew() -> int:
        before = int(utcnow().timestamp())
        guest = int(_vm("date", "+%s"))
        after = int(utcnow().timestamp())
        # A slow SSH round trip is not evidence of clock drift.
        return guest - min(max(guest, before), after)

    offset = skew()
    if abs(offset) <= 5:
        return
    print(f"{_VM}: correcting guest clock offset {offset:+d}s", flush=True)
    _ = _vm("sudo", "date", "-u", f"--set=@{int(utcnow().timestamp())}")
    remaining = skew()
    if abs(remaining) > 5:
        raise RuntimeError(f"{_VM}: guest clock still off by {remaining:+d}s")


def ensure_local_node() -> None:
    """Проверяем выделенный узел до запуска локального Sandbox."""
    from scripts.testing.kata_sdk import DEFAULT_KIT, prepare

    kit = Path(os.environ.get("LINNEX_KATA_KIT", DEFAULT_KIT))
    status = subprocess.run(
        ["limactl", "list", "--format", "{{.Status}}", _VM],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if not status:
        raise RuntimeError(f"Create {_VM} with python -m scripts.testing.sandbox_kata --cache {kit} up")
    if status == "Stopped":
        _start_node()
    elif status != "Running":
        raise RuntimeError(f"{_VM}: unexpected Lima status {status}")
    _back_guests_with_huge_pages()
    if "LINNEX_KATA_KIT" not in os.environ:
        _prepare_controller(kit)
    _verify_node()
    prepare(kit)


def _prepare_controller(kit: Path) -> None:
    """Restore only the pinned controller on the dedicated local Lima node."""
    from scripts.dev.sandbox_cargo import TARGET, TRIPLE, cargo

    expected = _node_digest(_CONTROLLER)
    local = kit / "sandbox-controller"
    if not _matches(local, expected):
        binary = TARGET / TRIPLE / "release/sandbox-controller"
        # Cargo takes the package cache lock even for a no-op build.
        if not _matches(binary, expected):
            cargo("build", "--release", "--target", TRIPLE, package="sandbox-controller")
        kit.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=kit) as staging:
            staged = Path(staging) / local.name
            _ = shutil.copy2(binary, staged)
            _verify(staged, expected)
            _ = staged.replace(local)
    if _vm("sha256sum", _CONTROLLER).split()[0].decode() != expected:
        _update_controller(kit)


def _install_node_file(source: Path, target: str, mode: str) -> bool:
    digest = _node_digest(target)
    _verify(source, digest)
    if _vm("sha256sum", target).split()[0].decode() == digest:
        return False
    staged = _vm("sudo", "mktemp", f"{target}.XXXXXXXX").decode().strip()
    try:
        _copy(source, "tee", staged)
        if _vm("sudo", "sha256sum", staged).split()[0].decode() != digest:
            raise ValueError(f"transfer checksum mismatch for {target}")
        _ = _vm("sudo", "chmod", mode, staged)
        if target == _CONTROLLER:
            _ = _vm("sudo", staged, "check")
        _ = _vm("sudo", "mv", "-T", staged, target)
    finally:
        _ = _vm("sudo", "rm", "-f", staged)
    return True


def _update_controller(kit: Path) -> None:
    """Install the verified controller and its systemd unit without replacing VM images."""
    _check_node()
    unit = "linnex-worker.service"
    digest = _node_digest(_CONTROLLER)
    _ = _install_node_file(kit / "sandbox-controller", _CONTROLLER, "755")
    changed = _install_node_file(_PROFILE / unit, f"/etc/systemd/system/{unit}", "644")
    if changed:
        _ = _vm("sudo", "systemctl", "daemon-reload")
    capacity_changed = _install_node_file(_PROFILE / "capacity.toml", "/etc/linnex/capacity.toml", "644")
    pid = _vm("systemctl", "show", "--value", "-p", "MainPID", unit).decode().strip()
    if (
        changed
        or capacity_changed
        or pid == "0"
        or _vm("sudo", "sha256sum", f"/proc/{pid}/exe").split()[0].decode() != digest
    ):
        _ = _vm("sudo", "systemctl", "restart", unit, timeout=720)
    _verify_node()


def _forward_alive(path: Path) -> bool:
    """A stopped Lima SSH master may leave a socket inode without a listener."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if path.is_symlink() or not path.is_socket():
        raise ValueError(f"Unexpected worker socket path: {path}")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(3)
        try:
            probe.connect(str(path))
        except FileNotFoundError:
            return False
        except ConnectionRefusedError:
            if not os.path.samestat(info, path.lstat()):
                raise RuntimeError(f"Worker socket changed during probe: {path}") from None
            path.unlink()
            return False
    return True


def _verify_node() -> None:
    _check_node()
    _ = _vm("sudo", "systemctl", "is-active", "linnex-worker.socket")
    if not _forward_alive(_SOCKET):
        _ = subprocess.run([
            "ssh", "-F", str(_LOCAL / "ssh.config"), "-O", "forward",
            "-L", f"{_SOCKET}:/run/linnex/operator/worker.sock", f"lima-{_VM}",
        ], check=True, timeout=15)
    _ = _vm("sudo", "systemctl", "is-active", "linnex-containerd")
    files = (_CONTROLLER, "/etc/linnex/capacity.toml", "/etc/systemd/system/linnex-worker.service")
    expected = [f"{_node_digest(path)}  {path}" for path in files]
    if _vm("sha256sum", *files).decode().splitlines() != expected:
        raise ValueError(
            "Sandbox node profile is stale. Run python -m scripts.testing.sandbox_kata "
            + f"--cache {local_kit()} update-controller"
        )
    _ = _vm("sudo", _CONTROLLER, "check")


def local_kit() -> Path:
    from scripts.testing.kata_sdk import DEFAULT_KIT

    location = Path(os.environ.get("LINNEX_KATA_KIT", DEFAULT_KIT))
    if not location.is_dir():
        raise FileNotFoundError(
            f"Missing Kata kit at {location}. Set LINNEX_KATA_KIT or see docs/research/sandbox/local-kata.md"
        )
    return location.resolve(strict=True)


def _test_programs() -> Path:
    from scripts.testing.kata_sdk import DEFAULT_KIT

    return Path(os.environ.get("LINNEX_KATA_KIT", DEFAULT_KIT)) / "test-programs"


def published_image(company_id: str, digest: str) -> Path:
    """Manifest of a program in the test store. The store outlives database resets."""
    if not company_id or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("expected a company and an OCI digest")
    scope = hashlib.sha256(company_id.encode()).hexdigest()
    return _test_programs() / scope / "published" / digest.removeprefix("sha256:")


def prune_programs(*, limit: int = 20 << 30) -> int:
    """Remove programs no later run can reuse. Call only while the stack is stopped.

    Tests create one-off companies, and each keeps its own copy of the SDK layers.
    Only the permanent system company repeats its programs. Above the limit its
    store is rebuilt from scratch.
    """
    root = _test_programs()
    if not root.is_dir():
        return 0
    reusable = hashlib.sha256(b"system").hexdigest()
    freed = 0
    for scope in root.iterdir():
        if scope.is_symlink() or not scope.is_dir() or not re.fullmatch(r"[0-9a-f]{64}", scope.name):
            continue  # Not a company store, for example .DS_Store.
        # A published manifest is a hard link to its blob.
        size = sum(file.stat().st_size for file in (scope / "blobs").rglob("*") if file.is_file())
        if scope.name != reusable or size > limit:
            shutil.rmtree(scope)
            freed += size
    return freed


async def warm_guest(company: str, program_id: str) -> None:
    """Wait for the existing controller to prepare one clean guest without running code."""
    from scripts.dev.sandbox_cargo import SANDBOX_BINARY

    process = await asyncio.create_subprocess_exec(
        SANDBOX_BINARY, "warm", company, program_id,
        env={**os.environ, **local_sandbox_env(testing=True)},
    )
    try:
        if await process.wait():
            raise RuntimeError(f"Sandbox failed to prepare a guest for {company}")
    finally:
        if process.returncode is None:
            process.kill()
            _ = await process.wait()


def node_probe(plan: dict[str, object]) -> None:
    from scripts.dev.sandbox_cargo import cargo

    cargo("run", "--release", "--example", "probe", plan=plan, extra=local_sandbox_env(testing=True))


def local_sandbox_env(*, testing: bool) -> dict[str, str]:
    from core.capabilities.runtime_executables import editor_runtime_env
    from core.capabilities.tokens import active_execution_token_public_key_b64
    from core.config import get_settings

    kit = local_kit()
    settings = get_settings()
    values = {
        "SANDBOX_EXEC__SOCKET": str(_SOCKET),
        "SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY": active_execution_token_public_key_b64(),
        "SANDBOX_EXEC__ENVIRONMENTS_DIR": str((kit / "sdk").resolve(strict=True)),
        "SANDBOX_EXEC__PROGRAMS_DIR": str(kit / ("test-programs" if testing else "programs")),
        "SANDBOX_EXEC__LSP_CACHE": str(_ROOT / ".sandbox-cache"),
        "BILLING__BALANCE_ENFORCEMENT_ENABLED": str(settings.billing.balance_enforcement_enabled).lower(),
        "BILLING__BALANCE_ENFORCEMENT_EXEMPT_COMPANY_IDS": json.dumps(
            settings.billing.balance_enforcement_exempt_company_ids,
        ),
        **editor_runtime_env(),
    }
    if not testing:
        database = settings.database
        if not database.shared_url or not database.tracing_url:
            raise ValueError("Sandbox requires shared and tracing databases")
        values.update({
            "DATABASE__SHARED_URL": database.shared_url,
            "DATABASE__TRACING_URL": database.tracing_url,
            "DATABASE__REDIS_URL": database.redis_url,
            "SERVER__FLOWS_SERVICE_URL": settings.server.get_flows_service_url(),
            "SERVER__FRONTEND_SERVICE_URL": settings.server.get_service_url("frontend"),
            "SERVER__OFFICE_SERVICE_URL": settings.server.get_service_url("office"),
            "SERVER__WIKI_SERVICE_URL": settings.server.get_service_url("wiki"),
            "SERVER__SEARCH_SERVICE_URL": settings.server.get_service_url("search"),
            "SERVER__WORKTRACKER_SERVICE_URL": settings.server.get_service_url("worktracker"),
        })
    return values


def _check_node() -> None:
    _check_kvm()
    cmdline = _vm("cat", "/proc/cmdline").decode().split()
    for register in ("group0", "group1", "common"):
        if f"kvm-arm.vgic_v3_{register}_trap=1" not in cmdline:
            raise RuntimeError("missing GICv3 trap on the nested KVM host")


class LocalReplica:
    """A digest already published into the local test store."""

    def __init__(self, company_id: str, digest: str) -> None:
        manifest = published_image(company_id, digest)
        self.scope: str = manifest.parents[1].name
        self.image: str = f"localhost/linnex/program@{digest}"
        _verify(manifest, manifest.name)

    def _images(self, *args: str) -> bytes:
        return _vm(
            "sudo", "/opt/linnex/bin/ctr", "-a", "/run/linnex/containerd.sock",
            "-n", f"linnex-{self.scope}", "images", *args,
        )

    def assert_installed(self) -> None:
        _ = self._images("inspect", self.image)

    def evict(self) -> None:
        """Wait for the warm pool to drain before simulating loss of the node copy."""
        self.assert_installed()
        deadline = time.monotonic() + 90
        while True:
            check = subprocess.run(
                [*_LIMA, "sudo", _CONTROLLER, "idle", self.scope],
                capture_output=True, timeout=15,
            )
            if check.returncode == 0:
                break
            if b"incomplete cleanup" not in check.stderr or time.monotonic() >= deadline:
                raise RuntimeError(check.stderr.decode())
            time.sleep(1)
        _ = self._images("rm", "--sync", self.image)
        if self.image in self._images("list", "-q").decode().splitlines():
            raise RuntimeError("test replica still installed")


def read_project(project: Path) -> dict[str, bytes]:
    """Снимок явного каталога на стенде. Ссылки и специальные файлы запрещены."""
    if project.is_symlink() or not project.is_dir():
        raise ValueError("expected a project directory")
    files: dict[str, bytes] = {}
    remaining = 50 << 20
    pending = [project]
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(project).as_posix()
            if path.is_symlink() or path.name in {".git", ".env"}:
                raise ValueError(f"unexpected project entry: {name}")
            if path.is_dir():
                pending.append(path)
                continue
            if not path.is_file() or len(files) >= 10_000:
                raise ValueError(f"invalid project file: {name}")
            with path.open("rb") as stream:
                content = stream.read(remaining + 1)
            if len(content) > remaining:
                raise ValueError("project exceeds 50 MiB")
            remaining -= len(content)
            files[name] = content
    return files


class _Args(argparse.Namespace):
    cpus: int = 4
    memory_gib: int = 4
    command: str = ""
    cache: Path = Path()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--cache", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    _ = commands.add_parser("update-controller")
    up = commands.add_parser("up")
    _ = up.add_argument("--cpus", type=int, default=4, choices=range(1, 33))
    _ = up.add_argument("--memory-gib", type=int, default=4, choices=range(2, 65))
    args = parser.parse_args(namespace=_Args())
    cache = args.cache.resolve(strict=True)
    if args.command == "update-controller":
        from scripts.testing.stack_lock import acquire_stack

        with acquire_stack(wait=True):
            _update_controller(cache)
        return
    with tempfile.TemporaryDirectory() as workspace:
        bundle = Path(workspace) / "node.tar"
        _bundle(cache, bundle)
        _create(cache, cpus=args.cpus, memory_gib=args.memory_gib)
        _install(bundle)


if __name__ == "__main__":
    main()
