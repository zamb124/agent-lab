"""The FT bootstrap must distinguish source-only pins from wheels for the running ABI."""

import pytest

from scripts.gates.repo.ft_wheels import source_pins


def test_only_active_source_pins_are_built() -> None:
    exported = """ready==1 --hash=sha256:ready
native==1 \\
    --hash=sha256:wrongabi \\
    --hash=sha256:source
inactive==1 ; python_version < '3' --hash=sha256:unreachable"""
    lock = b"""
[[package]]
name = "ready"
version = "1"
source = { registry = "https://example.org" }
wheels = [{ url = "https://example.org/ready-1-py3-none-any.whl" }]
[[package]]
name = "native"
version = "1"
source = { registry = "https://example.org" }
sdist = { hash = "sha256:source" }
wheels = [{ url = "https://example.org/native-1-cp27-cp27m-win32.whl" }]
"""
    assert source_pins(exported, lock) == ["native==1 --hash=sha256:source"]
    with pytest.raises(ValueError, match="Missing locked source hash for native"):
        _ = source_pins(exported.replace("sha256:source", "sha256:other"), lock)
