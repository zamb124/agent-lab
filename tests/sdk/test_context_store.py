"""Profiles stay local to the CLI process and never contain a bearer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from platform_sdk import oauth
from platform_sdk.errors import PlatformCliError


def _cli(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "platform_sdk.cli", *args],
        cwd=path.parent,
        env={"PLATFORM_CONFIG": str(path), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "profiles.toml"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from platform_sdk.context_store import StoredContext, save_context
for name in ["acme", "qa team"]:
    save_context(name, StoredContext(host="https://acme.example", oauth_account="a" * 32))
""",
        ],
        cwd=tmp_path,
        env={"PLATFORM_CONFIG": str(path), "PATH": os.environ["PATH"]},
        check=True,
        timeout=20,
    )
    assert result.returncode == 0
    assert "api_key" not in path.read_text() and "oauth_account" in path.read_text()
    assert path.stat().st_mode & 0o077 == 0
    assert _cli(path, "context-use", "acme").returncode == 0
    listing = _cli(path, "context-ls")
    assert json.loads(listing.stdout) == {"current": "acme", "contexts": ["acme", "qa team"]}
    duplicate = _cli(
        path, "login", "--host", "https://other.example", "--name", "acme", "--no-browser"
    )
    assert duplicate.returncode == 2 and "another company" in duplicate.stderr
    unchanged = _cli(path, "context-ls")
    assert unchanged.returncode == 0
    assert unchanged.stdout == listing.stdout


@pytest.mark.parametrize(
    "raw",
    [
        "current = 1\n",
        'current="acme"\n[contexts.acme]\nhost="https://acme.example"\napi_key="sensitive-token"',
    ],
)
def test_invalid_context_is_not_exposed_or_rewritten(tmp_path: Path, raw: str) -> None:
    path = tmp_path / "profiles.toml"
    path.write_text(raw)
    for args in [("context-use", "acme"), ("whoami",)]:
        result = _cli(path, *args)
        assert result.returncode == 2
        assert "sensitive-token" not in result.stdout + result.stderr
        assert path.read_text() == raw


@pytest.mark.parametrize(
    "host",
    [
        "http://example.org",
        "https://u:p@example.org",
        "https://example.org/other",
        "https://example.org?x=y",
    ],
)
def test_login_requires_a_company_origin(host):
    with pytest.raises(PlatformCliError):
        oauth.origin(host)
