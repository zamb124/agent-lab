"""Снимок файлов для локального испытания Kata."""

from pathlib import Path

import pytest

from scripts.gates.backend.sandbox_exec_isolation import check_guest_release, check_kata_profile
from scripts.testing.sandbox_kata import read_project


def test_project_preserves_nested_paths_bytes_and_empty_files(tmp_path: Path) -> None:
    root = tmp_path / "source"
    (root / "код").mkdir(parents=True)
    _ = (root / "код/start").write_bytes(b"\x00\x80\xff")
    _ = (root / "sandbox.toml").write_bytes(b"")
    files = read_project(root)
    _ = root.rename(tmp_path / "moved")
    assert files == {"код/start": b"\x00\x80\xff", "sandbox.toml": b""}


@pytest.mark.parametrize("entry", [".git", ".env", "linked-file", "linked-dir"])
def test_project_rejects_unexpected_entries(tmp_path: Path, entry: str) -> None:
    root = tmp_path / "source"
    root.mkdir()
    outside = tmp_path / "outside"
    _ = outside.write_bytes(b"external")
    path = root / entry
    if entry == "linked-file":
        path.symlink_to(outside)
    elif entry == "linked-dir":
        path.symlink_to(tmp_path)
    elif entry == ".git":
        path.mkdir()
    else:
        path.touch()
    with pytest.raises(ValueError, match="unexpected project entry"):
        _ = read_project(root)


def test_project_limit_applies_to_the_whole_tree(tmp_path: Path) -> None:
    for name in ("a", "b"):
        with (tmp_path / name).open("wb") as output:
            _ = output.truncate((25 << 20) + 1)
    with pytest.raises(ValueError, match="50 MiB"):
        _ = read_project(tmp_path)


@pytest.mark.parametrize(
    ("setting", "replacement"),
    [
        (b"init=/usr/bin/kata-agent", b"init=/sbin/init"),
        (b'internetworking_model = "none"', b'internetworking_model = "tcfilter"'),
        (b"disable_new_netns = false", b"disable_new_netns = true"),
        (b"disable_seccomp = false", b"disable_seccomp = true"),
        (b"enable_annotations = []", b'enable_annotations = ["kernel_params"]'),
        (b'hypervisor_name = "clh"', b'hypervisor_name = "unknown"'),
    ],
)
def test_profile_gate_rejects_changes(setting: bytes, replacement: bytes) -> None:
    profile = Path("deploy/sandbox/configuration-clh-runtime-rs.toml").read_bytes()
    assert check_kata_profile(profile) == []
    assert check_kata_profile(profile.replace(setting, replacement))


def test_guest_release_requires_one_binary_across_catalogs(tmp_path: Path) -> None:
    guest = tmp_path / "apps/sandbox/guest"
    (guest / "src").mkdir(parents=True)
    (guest / "Cargo.toml").touch()
    (guest / "src/main.rs").touch()
    docs = tmp_path / "docs/research/sandbox"
    docs.mkdir(parents=True)
    sdk = docs / "sdk-arm64.sha256"
    environments = docs / "environments.sha256"
    digest = "a" * 64
    _ = sdk.write_text(f"{digest}  sdk/python/task-arm64\n")
    _ = environments.write_text(f"{digest}  environments/go/task-arm64\n")
    assert check_guest_release(tmp_path) == []
    (guest / "go.mod").touch()
    assert check_guest_release(tmp_path)
    (guest / "go.mod").unlink()
    _ = sdk.write_text(f"{'b' * 64}  sdk/python/task-arm64\n")
    assert check_guest_release(tmp_path)
    _ = sdk.write_text(f"{digest}  sdk/python/runtime.tar\n")
    assert check_guest_release(tmp_path)


def test_sdk_cache_distinguishes_server_templates_from_guest_layers(tmp_path: Path) -> None:
    from scripts.testing.kata_sdk import _revision

    sdk = tmp_path / "sdk"
    sdk.mkdir()
    initial = _revision(tmp_path)
    for name in ("csharp.tpl", "python.debug.tpl", "go.toml"):
        _ = (sdk / name).write_text("server")
    assert _revision(tmp_path) == initial
    for name in ("launcher.cs", "python-linux-arm64.txt", "package-lock.json"):
        _ = (sdk / name).write_text("layer")
        updated = _revision(tmp_path)
        assert updated != initial
        initial = updated


def test_sdk_does_not_accept_a_python_only_receipt(tmp_path: Path) -> None:
    from scripts.testing.kata_sdk import verify

    receipt = tmp_path / "partial.sha256"
    _ = receipt.write_text(f"{'a' * 64}  sdk/python/task-arm64\n")
    with pytest.raises(ValueError, match="inventory mismatch"):
        verify(tmp_path, receipt)


@pytest.mark.parametrize("name", ["sdk/../outside", "sdk/java/task-arm64", "/tmp/sdk/runtime.tar"])
def test_sdk_rejects_ambiguous_receipt_paths(tmp_path: Path, name: str) -> None:
    from scripts.testing.kata_sdk import verify

    receipt = tmp_path / "invalid.sha256"
    _ = receipt.write_text(f"{'a' * 64}  sdk/java/task-arm64\n{'b' * 64}  {name}\n")
    with pytest.raises(ValueError, match="Invalid SDK entry"):
        verify(tmp_path, receipt)


def test_sdk_requires_language_aliases(tmp_path: Path) -> None:
    from scripts.testing.kata_sdk import DOCS, verify

    with pytest.raises(ValueError, match="javascript"):
        verify(tmp_path, DOCS / "sdk-arm64.sha256")


def test_base_layer_corruption_invalidates_the_cached_digest(tmp_path: Path) -> None:
    import hashlib

    from scripts.testing.kata_sdk import _check

    name = "environments/rust/runtime.tar"
    layer = tmp_path / name
    layer.parent.mkdir(parents=True)
    _ = layer.write_bytes(b"first")
    manifest = {name: hashlib.sha256(layer.read_bytes()).hexdigest()}
    _check(tmp_path, manifest, manifest)
    _ = layer.write_bytes(b"other")
    with pytest.raises(ValueError, match="Unexpected Sandbox digest"):
        _check(tmp_path, manifest, manifest)


def test_forward_reuses_a_listener_and_removes_only_a_stale_socket(tmp_path: Path) -> None:
    import socket
    from tempfile import TemporaryDirectory

    from scripts.testing.sandbox_kata import _forward_alive

    # Darwin limits Unix socket paths to 103 bytes. Pytest paths may be longer.
    with TemporaryDirectory(dir="/tmp") as directory:
        path = Path(directory) / "worker.sock"
        assert not _forward_alive(path)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(path))
            server.listen()
            assert _forward_alive(path)
        assert not _forward_alive(path)
        assert not path.exists()
    regular = tmp_path / "worker.sock"
    regular.touch()
    with pytest.raises(ValueError, match="Unexpected worker socket"):
        _ = _forward_alive(regular)
    assert regular.is_file()
