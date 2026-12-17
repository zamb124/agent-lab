"""Локальный Linux/arm64 с KVM на Apple Silicon. Использует только локальный комплект."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path

from pydantic import TypeAdapter

from apps.sandbox.worker import CTR, KATA_RUNTIME, PROGRAM_IMAGE, KataClient
from core.sandbox.build import BuildEnvironment, Environment, ProgramBuild
from core.sandbox.program import Digest, ProgramStore
from core.types import parse_json_object

_VM = "linnex-sandbox"
_ROOT = Path(__file__).resolve().parents[2]
_PROFILE = _ROOT / "deploy" / "sandbox"
_UBUNTU = "acb311a9343b123eab094ffd2bc21ba29dea96a39d40f24f0aff3feef1492a89"
_KATA = "9dd4407d4b756858fe9ce33322a605f5a932743839a8ec47108e8513dcc3aaa3"
_CTR = "31c76b73c798aab4917ffd8664df0b97e9f378ad217b1edde81cc3bff1bcf19b"
_LIMA = ("limactl", "shell", "--workdir", "/tmp", _VM)
LOCAL_NODE_PYTHON = (*_LIMA, "sudo", "python3")
LOCAL_WORKER_COMMAND = (*LOCAL_NODE_PYTHON, "/opt/linnex/worker.py")
_CONFIG = "configuration-clh-runtime-rs.toml"
_GIC_CONFIG = "90-linnex-kvm.cfg"


def _verify(file: Path, expected: str) -> None:
    with file.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != expected:
            raise ValueError(f"unexpected SHA-256: {file.name}")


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
            (_PROFILE / _CONFIG, "etc/kata-containers/runtime-rs/configuration.toml"),
            (_PROFILE / _GIC_CONFIG, f"etc/default/grub.d/{_GIC_CONFIG}"),
            (_PROFILE / "linnex-containerd.service", "etc/systemd/system/linnex-containerd.service"),
            (_PROFILE / "containerd.toml", "etc/linnex/containerd.toml"),
            (_PROFILE / "capacity.toml", "etc/linnex/capacity.toml"),
            (_ROOT / "apps/sandbox/worker.py", "opt/linnex/worker.py"),
        ):
            header = tarfile.TarInfo(name)
            header.size = file.stat().st_size
            header.mode = 0o644
            with file.open("rb") as reader:
                tar.addfile(header, reader)


def _install(bundle: Path) -> None:
    _check_kvm()
    _ = _vm("sudo", "test", "!", "-e", "/opt/linnex/bin/containerd")
    _copy(bundle, "tar", "-xf", "-", "-C", "/")
    _ = _vm("sudo", "update-grub")
    _ = _vm("sudo", "systemctl", "enable", "linnex-containerd")
    _ = subprocess.run(["limactl", "stop", _VM], check=True, timeout=120)
    _start_node()
    _verify_node()


def _start_node() -> None:
    _ = subprocess.run(
        ["limactl", "start", "--tty=false", "--timeout=6m", _VM], check=True, timeout=420
    )


def ensure_local_node() -> None:
    """Проверяем выделенный узел до запуска локального Sandbox."""
    kit = local_kit()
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
    _verify_node()


def _verify_node() -> None:
    _check_node()
    _verify(_ROOT / "apps/sandbox/worker.py", _vm("sha256sum", "/opt/linnex/worker.py").split()[0].decode())
    _ = _vm("sudo", "systemctl", "is-active", "linnex-containerd")
    _ = _vm("sudo", *CTR, "version")


def local_kit() -> Path:
    location = os.environ.get("LINNEX_KATA_KIT", ".sandbox-cache/kata/arm64-4.4.0")
    return Path(location).resolve(strict=True)


def local_sandbox_env(*, testing: bool) -> dict[str, str]:
    kit = local_kit()
    return {
        "SANDBOX_EXEC__WORKER_COMMAND": json.dumps(LOCAL_WORKER_COMMAND),
        "SANDBOX_EXEC__ENVIRONMENTS_DIR": str((kit / "sdk").resolve(strict=True)),
        "SANDBOX_EXEC__PROGRAMS_DIR": str(kit / ("test-programs" if testing else "programs")),
    }


def local_worker(store: ProgramStore) -> KataClient:
    return KataClient(LOCAL_WORKER_COMMAND, scope=store.scope)


def evict(worker: KataClient, digest: str) -> None:
    pinned = TypeAdapter(Digest).validate_python(digest)
    _ = _vm(
        "sudo", *CTR, "--namespace", f"linnex-{worker.scope}",
        "images", "remove", f"{PROGRAM_IMAGE}@{pinned}",
    )


def check_idle(worker: KataClient) -> None:
    for resource in ("tasks", "containers"):
        remaining = _vm(
            "sudo", *CTR, "--namespace", f"linnex-{worker.scope}",
            resource, "list", "-q",
        )
        if remaining.strip():
            raise RuntimeError(f"residual {resource} after termination")


async def _run(store: ProgramStore, digest: str, payload: bytes) -> bytes:
    async with local_worker(store).reserve(digest, build=False, timeout=60) as attempt:
        return await attempt.assign(payload)


def _check_node() -> None:
    _check_kvm()
    cmdline = _vm("cat", "/proc/cmdline").decode().split()
    for register in ("group0", "group1", "common"):
        if f"kvm-arm.vgic_v3_{register}_trap=1" not in cmdline:
            raise RuntimeError("missing GICv3 trap on the nested KVM host")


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


def _publish(
    cache: Path, project: Path, environment: BuildEnvironment, store: ProgramStore
) -> str:
    _check_node()
    if environment.architecture != "arm64":
        raise ValueError("local node requires linux/arm64")
    build = ProgramBuild.from_environment(cache, environment, store, read_project(project))
    return asyncio.run(build.deploy(local_worker(store), timeout=90))


def _verify_runtime(cache: Path, base_digest: str) -> None:
    owner = uuid.uuid4().hex
    root = cache / "programs"
    base = Environment(digest=base_digest, packages=frozenset())
    environment = BuildEnvironment(
        architecture="arm64", builder=base, runtime=base,
        shim_digest="sha256:" + hashlib.sha256((cache / "task-arm64").read_bytes()).hexdigest(),
    )
    published = _publish(
        cache, _ROOT / "docs/research/sandbox/php-semver", environment,
        ProgramStore(root, company_id=owner, max_bytes=1 << 30),
    )
    cold = ProgramStore(root, company_id=owner, max_bytes=1 << 30)
    cold.export(published, cache / "published.tar", architecture="arm64")
    _check_program(cold, published)


def _restore(cache: Path, published: str) -> None:
    _check_node()
    if _vm("ip", "-4", "route", "show", "default") or _vm("ip", "-6", "route", "show", "default"):
        raise RuntimeError("restore requires a worker without an external route")
    if _vm("sudo", *CTR, "namespaces", "list", "-q").strip():
        raise RuntimeError("restore requires a clean containerd node")
    owner = uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as workspace:
        staging = Path(workspace)
        store = ProgramStore(staging, company_id=owner, max_bytes=1 << 30)
        _ = store.publish(cache / "published.tar", digest=published, architecture="arm64")
        archive = staging / "program.tar"
        store.export(published, archive, architecture="arm64")
        asyncio.run(local_worker(store).install(archive))
        _check_program(store, published)


def _check_program(store: ProgramStore, published: str) -> None:
    boots = {_vm("cat", "/proc/sys/kernel/random/boot_id").decode().strip()}
    host = _vm("uname", "-r").decode().strip()
    for version, expected in (("2.5.1", True), ("3.0.0", False)):
        payload = json.dumps({"args": {"version": version}, "state": {"n": 5}, "metadata": {}})
        raw = asyncio.run(_run(store, published, payload.encode()))
        response = parse_json_object(raw, "PHP proof")
        boot = response.get("boot")
        if (
            not isinstance(boot, str) or not boot or boot in boots
            or response.get("kernel") in {None, host} or response.get("ok") is not expected
            or response.get("state") != {"n": 5} or response.get("routes") != 0
            or response.get("source") is not False or response.get("writable") is not False
        ):
            raise RuntimeError(f"unexpected Kata result {response}")
        check_idle(local_worker(store))
        boots.add(boot)
        print(json.dumps({"program": published, "version": version, **response}))


class _Args(argparse.Namespace):
    cpus: int = 4
    memory_gib: int = 4
    command: str = ""
    cache: Path = Path()
    digest: str = ""
    project: Path = Path()
    environment: Path = Path()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--cache", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    up = commands.add_parser("up")
    _ = up.add_argument("--cpus", type=int, default=4, choices=range(1, 33))
    _ = up.add_argument("--memory-gib", type=int, default=4, choices=range(2, 65))
    publish = commands.add_parser("publish")
    _ = publish.add_argument("--project", type=Path, required=True)
    _ = publish.add_argument("--environment", type=Path, required=True)
    for command in ("verify", "restore", "run"):
        _ = commands.add_parser(command).add_argument("--digest", required=True)
    args = parser.parse_args(namespace=_Args())
    cache = args.cache.resolve(strict=True)
    store = ProgramStore(cache / "programs", company_id="local", max_bytes=1 << 30)
    if args.command == "publish":
        environment = BuildEnvironment.model_validate_json(args.environment.read_bytes())
        print(_publish(cache, args.project, environment, store))
    elif args.command == "run":
        raw = asyncio.run(_run(store, args.digest, sys.stdin.buffer.read((1 << 20) + 1)))
        _ = sys.stdout.buffer.write(raw)
    elif args.command == "up":
        with tempfile.TemporaryDirectory() as workspace:
            bundle = Path(workspace) / "node.tar"
            _bundle(cache, bundle)
            _create(cache, cpus=args.cpus, memory_gib=args.memory_gib)
            _install(bundle)
    elif args.command == "restore":
        _restore(cache, args.digest)
    else:
        _verify_runtime(cache, args.digest)


if __name__ == "__main__":
    main()
