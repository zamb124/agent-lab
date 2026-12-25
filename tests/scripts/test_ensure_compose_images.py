"""Regression tests for Cloud.ru pull-or-build test compose image resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.testing import ensure_compose_images as module


def _patch_main_inputs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    local_refs: set[str],
) -> None:
    for name in ("TEST_IMAGE_REGISTRY", "TEST_IMAGES_FORCE_BUILD", "TEST_IMAGES_PUSH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(module, "ENV_FILE", tmp_path / ".env.test-compose-images")

    def content_hash(paths: list[Path]) -> str:
        assert paths
        return "a2a123456789"

    def local_image_exists(ref: str) -> bool:
        return ref in local_refs

    monkeypatch.setattr(module, "_content_hash", content_hash)
    monkeypatch.setattr(module, "_local_image_exists", local_image_exists)


def test_exact_local_image_does_not_require_registry_auth(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fully cached compose image starts without registry probe or docker login."""
    a2a_ref = "linnex.cr.cloud.ru/agent-lab-test-a2a:a2a123456789"
    _patch_main_inputs(monkeypatch, tmp_path, local_refs={a2a_ref})

    def fail_auth(registry: str) -> bool:
        raise AssertionError(f"registry auth must not run for local hit: {registry}")

    def fail_build(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("cached exact image must not be rebuilt")

    monkeypatch.setattr(module, "_ensure_registry_access", fail_auth)
    monkeypatch.setattr(module, "_docker_build", fail_build)

    assert module.main() == 0

    values = module.ENV_FILE.read_text(encoding="utf-8")
    assert f"AGENT_LAB_TEST_A2A_IMAGE={a2a_ref}" in values
    assert "AGENT_LAB_IMAGE=" not in values
    assert "AGENT_LAB_TEST_IMAGE=" not in values
    assert "TEST_BASE_IMAGE=" not in values


def test_missing_exact_image_pulls_only_exact_tag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cache miss probes registry once and never substitutes latest for exact tag."""
    a2a_ref = "linnex.cr.cloud.ru/agent-lab-test-a2a:a2a123456789"
    _patch_main_inputs(monkeypatch, tmp_path, local_refs=set())
    auth_calls = 0
    pulls: list[str] = []

    def registry_ready(_registry: str) -> bool:
        nonlocal auth_calls
        auth_calls += 1
        return True

    def fake_pull(ref: str) -> bool:
        pulls.append(ref)
        return True

    def fail_build(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("successful exact pull must not fall through to build")

    monkeypatch.setattr(module, "_ensure_registry_access", registry_ready)
    monkeypatch.setattr(module, "_docker_pull", fake_pull)
    monkeypatch.setattr(module, "_docker_build", fail_build)

    assert module.main() == 0
    assert auth_calls == 1
    assert pulls == [a2a_ref]


def test_missing_exact_image_builds_exact_tag_when_pull_misses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Registry miss falls back to building the same immutable tag."""
    a2a_ref = "linnex.cr.cloud.ru/agent-lab-test-a2a:a2a123456789"
    _patch_main_inputs(monkeypatch, tmp_path, local_refs=set())
    builds: list[str] = []

    def registry_ready(_registry: str) -> bool:
        return True

    def pull_misses(_ref: str) -> bool:
        return False

    def fake_build(_spec: module.ImageSpec, image_ref: str, _build_args: dict[str, str] | None = None) -> None:
        builds.append(image_ref)

    monkeypatch.setattr(module, "_ensure_registry_access", registry_ready)
    monkeypatch.setattr(module, "_docker_pull", pull_misses)
    monkeypatch.setattr(module, "_docker_build", fake_build)

    assert module.main() == 0
    assert builds == [a2a_ref]
    values = module.ENV_FILE.read_text(encoding="utf-8")
    assert f"AGENT_LAB_TEST_A2A_IMAGE={a2a_ref}" in values


@pytest.mark.parametrize("detail", ["Cannot connect to the Docker daemon", "permission denied"])
def test_failed_inspect_is_not_a_cache_miss(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, detail: str) -> None:
    cli = tmp_path / "docker"
    _ = cli.write_text(f"#!/bin/sh\necho '{detail}' >&2\nexit 1\n")
    cli.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(RuntimeError, match=detail):
        _ = module._local_image_exists("test:local")
    _ = cli.write_text("#!/bin/sh\necho 'Error: No such image: test:local' >&2\nexit 1\n")
    assert not module._local_image_exists("test:local")
