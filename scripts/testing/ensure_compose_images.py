#!/usr/bin/env python3
"""
Pull-or-build the test A2A compose image from Cloud.ru before docker-compose-test up.

Пишет .env.test-compose-images для подстановки в docker-compose-test.yaml.
Сначала использует exact image из локального Docker cache; registry auth и pull
выполняются только при cache miss. При отсутствии образа в registry — локальная
сборка; push только при TEST_IMAGES_PUSH=1.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NoReturn, cast

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env.test-compose-images"
DEFAULT_REGISTRY = "linnex.cr.cloud.ru"
CLOUD_RU_HOST = "linnex.cr.cloud.ru"
DOCKER_PLATFORM = "linux/amd64"

ProbeStatus = Literal["ok", "missing", "unauthorized", "network"]


@dataclass(frozen=True)
class ImageSpec:
    env_key: str
    repository_suffix: str
    tag: str
    dockerfile: Path
    target: str
    build_args: dict[str, str]


def _run(
    args: list[str],
    *,
    check: bool = True,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = 30,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=timeout,
    )
    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "no output"
        raise RuntimeError(f"{' '.join(args[:3])} failed: {detail[-2000:]}")
    return result


def _fail(message: str) -> NoReturn:
    raise RuntimeError(message)


def _print_step(message: str) -> None:
    print(f"[test-images] {message}", flush=True)


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _registry() -> str:
    registry = os.environ.get("TEST_IMAGE_REGISTRY", DEFAULT_REGISTRY).strip().rstrip("/")
    if not registry:
        _fail("TEST_IMAGE_REGISTRY не должен быть пустым")
    return registry


def _registry_host(registry: str) -> str:
    return registry.split("/", 1)[0]


def _image_ref(registry: str, spec_or_suffix: ImageSpec | str, tag: str | None = None) -> str:
    if isinstance(spec_or_suffix, ImageSpec):
        return f"{registry}/{spec_or_suffix.repository_suffix}:{spec_or_suffix.tag}"
    if tag is None:
        raise TypeError("tag is required for repository suffix")
    return f"{registry}/{spec_or_suffix}:{tag}"


def _content_hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda p: str(p)):
        if path.is_file():
            digest.update(str(path.relative_to(PROJECT_ROOT)).encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file():
                    digest.update(str(child.relative_to(PROJECT_ROOT)).encode())
                    digest.update(b"\0")
                    digest.update(child.read_bytes())
                    digest.update(b"\0")
    return digest.hexdigest()[:12]


def a2a_content_hash() -> str:
    return _content_hash(
        [
            PROJECT_ROOT / "apps" / "test_a2a_sample" / "Dockerfile",
            PROJECT_ROOT / "apps" / "test_a2a_sample" / "main.py",
            PROJECT_ROOT / "apps" / "test_a2a_sample" / "simple_agent.py",
        ]
    )


def required_image_specs(a2a_hash: str) -> tuple[ImageSpec, ...]:
    a2a = ImageSpec(
        env_key="AGENT_LAB_TEST_A2A_IMAGE",
        repository_suffix="agent-lab-test-a2a",
        tag=a2a_hash,
        dockerfile=PROJECT_ROOT / "apps" / "test_a2a_sample" / "Dockerfile",
        target="",
        build_args={},
    )
    return (a2a,)


def _local_image_exists(image_ref: str) -> bool:
    _print_step(f"inspect {image_ref}")
    try:
        result = _run(["docker", "image", "inspect", image_ref], check=False, timeout=15)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Docker Engine не ответил на docker image inspect за 15 с") from error
    if result.returncode != 0:
        if "no such image" in result.stderr.lower() or "no such object" in result.stderr.lower():
            return False
        _fail(f"docker image inspect failed: {result.stderr.strip()[-500:]}")
    try:
        payload = cast(list[dict[str, object]], json.loads(result.stdout))
    except json.JSONDecodeError as error:
        raise RuntimeError("docker image inspect returned invalid JSON") from error
    if not payload:
        _fail("docker image inspect returned no image metadata")
    image = payload[0]
    return image.get("Os") == "linux" and image.get("Architecture") == "amd64"


def _docker_config_auths() -> dict[str, object]:
    config_path = Path.home() / ".docker" / "config.json"
    if not config_path.exists():
        return {}
    try:
        data = cast(dict[str, object], json.loads(config_path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return {}
    auths = cast(object, data.get("auths"))
    return cast(dict[str, object], auths) if isinstance(auths, dict) else {}


def _docker_has_registry_credentials(registry_host: str) -> bool:
    for key in _docker_config_auths():
        if registry_host in key:
            return True
    return False


def _keychain_secret(account: str) -> str:
    if sys.platform != "darwin":
        return ""
    security = shutil.which("security")
    if not security:
        return ""
    result = _run(
        [security, "find-generic-password", "-s", "cloudru-linnex", "-a", account, "-w"],
        check=False,
    )
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _cloud_ru_credentials() -> tuple[str, str] | None:
    key_id = os.environ.get("CLOUD_RU_KEY_ID", "").strip()
    key_secret = os.environ.get("CLOUD_RU_KEY_SECRET", "").strip()
    if key_id and key_secret:
        return key_id, key_secret
    key_id = key_id or _keychain_secret("key-id")
    key_secret = key_secret or _keychain_secret("key-secret")
    if key_id and key_secret:
        return key_id, key_secret
    return None


def _docker_login_cloud_ru(registry_host: str) -> bool:
    credentials = _cloud_ru_credentials()
    if credentials is None:
        return False
    key_id, key_secret = credentials
    result = _run(
        ["docker", "login", registry_host, "-u", key_id, "--password-stdin"],
        input_text=f"{key_secret}\n",
        check=False,
    )
    return result.returncode == 0


def _classify_manifest_error(stderr: str) -> ProbeStatus:
    lowered = stderr.lower()
    if any(marker in lowered for marker in ("manifest unknown", "not found", "no such manifest")):
        return "missing"
    if any(
        marker in lowered
        for marker in ("unauthorized", "authentication required", "no basic auth credentials", "denied")
    ):
        return "unauthorized"
    return "network"


def _inspect_base_image(registry: str) -> tuple[ProbeStatus, str]:
    base_ref = _image_ref(registry, "agent-lab-base", "latest")
    try:
        result = _run(["docker", "manifest", "inspect", base_ref], check=False, timeout=10)
    except subprocess.TimeoutExpired:
        return "network", f"docker manifest inspect {base_ref} timeout"
    if result.returncode == 0:
        return "ok", ""
    detail = result.stderr.strip() or result.stdout.strip() or "docker manifest inspect failed"
    return _classify_manifest_error(detail), detail


def _probe_registry(registry: str) -> tuple[ProbeStatus, str]:
    last_status: ProbeStatus = "network"
    last_detail = ""
    for attempt in range(1, 4):
        status, detail = _inspect_base_image(registry)
        if status != "network":
            return status, detail
        last_status, last_detail = status, detail
        if attempt < 3:
            delay = attempt * 2
            _print_step(f"registry probe network error, retry {attempt}/3 через {delay}s")
            time.sleep(delay)
    return last_status, last_detail


def _ensure_registry_access(registry: str) -> bool:
    registry_host = _registry_host(registry)
    if registry_host == CLOUD_RU_HOST and not _docker_has_registry_credentials(registry_host):
        if _docker_login_cloud_ru(registry_host):
            _print_step(f"docker login {registry_host} выполнен из Cloud.ru key")
        else:
            _print_step(f"нет docker credentials для {registry_host}; pull пропускается, missing image будет собран локально")

    status, detail = _probe_registry(registry)
    if status == "ok":
        return True
    if status == "missing":
        _print_step(f"в registry {registry} нет agent-lab-base:latest; exact images всё равно probing pull")
        return True
    if status == "unauthorized":
        _print_step(f"registry {registry_host} не принимает credentials; pull пропускается. Проверьте CLOUD_RU_KEY_ID/CLOUD_RU_KEY_SECRET или docker login")
    else:
        _print_step(f"registry {registry_host} недоступен по сети; pull пропускается")
    if detail:
        print(f"[test-images] probe detail: {detail[-500:]}", file=sys.stderr)
    return False


def _docker_pull(image_ref: str) -> bool:
    result = subprocess.run(["docker", "pull", "--platform", DOCKER_PLATFORM, image_ref], check=False, timeout=300)
    return result.returncode == 0


def _docker_build(spec: ImageSpec, image_ref: str, build_args: dict[str, str] | None = None) -> None:
    _print_step(f"build {image_ref} target={spec.target or '-'}")
    args = [
        "docker",
        "build",
        "--platform",
        DOCKER_PLATFORM,
        "-f",
        str(spec.dockerfile),
    ]
    if spec.target:
        args.extend(["--target", spec.target])
    for key, value in (build_args or spec.build_args).items():
        args.extend(["--build-arg", f"{key}={value}"])
    args.extend(["-t", image_ref, str(PROJECT_ROOT)])
    result = subprocess.run(args, check=False, timeout=900)
    if result.returncode != 0:
        _fail(f"docker build {image_ref} failed with exit code {result.returncode}")


def _docker_push(image_ref: str) -> None:
    _print_step(f"push {image_ref}")
    result = subprocess.run(["docker", "push", image_ref], check=False, timeout=300)
    if result.returncode != 0:
        _fail(f"docker push {image_ref} failed with exit code {result.returncode}")


def _ensure_image(
    spec: ImageSpec,
    registry: str,
    *,
    try_pull: bool,
    registry_ready: Callable[[], bool],
    push: bool,
) -> str:
    image_ref = _image_ref(registry, spec)
    if _local_image_exists(image_ref):
        _print_step(f"local hit {image_ref}")
        return image_ref

    if try_pull and registry_ready():
        _print_step(f"pull {image_ref}")
        if _docker_pull(image_ref):
            return image_ref
        _print_step(f"exact image {image_ref} недоступен; собираю локально")
    else:
        _print_step(f"pull пропущен для {image_ref}; собираю локально")

    _docker_build(spec, image_ref)
    if push:
        _docker_push(image_ref)
    return image_ref


def _write_env_file(registry: str, refs: dict[str, str]) -> None:
    lines = [f"TEST_IMAGE_REGISTRY={registry}"]
    for key in sorted(refs):
        lines.append(f"{key}={refs[key]}")
    _ = ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        display_path = str(ENV_FILE.relative_to(PROJECT_ROOT))
    except ValueError:
        display_path = str(ENV_FILE)
    _print_step(f"wrote {display_path}")


def main() -> int:
    registry = _registry()
    specs = required_image_specs(a2a_content_hash())

    try_pull = not _env_flag("TEST_IMAGES_FORCE_BUILD")
    push = _env_flag("TEST_IMAGES_PUSH")
    pull_ready: bool | None = None

    def registry_ready() -> bool:
        nonlocal pull_ready
        if pull_ready is None:
            pull_ready = _ensure_registry_access(registry)
        return pull_ready

    refs = {
        spec.env_key: _ensure_image(
            spec,
            registry,
            try_pull=try_pull,
            registry_ready=registry_ready,
            push=push,
        )
        for spec in specs
    }
    _write_env_file(registry, refs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
