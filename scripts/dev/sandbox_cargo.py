"""One Rust toolchain and target directory for Sandbox, the guest and probes."""

import json
import subprocess
from functools import cache
from pathlib import Path

from scripts.dev.bootstrap_runtimes import runtime_path_env

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / ".sandbox-cache/rust-target"
SANDBOX_BINARY = TARGET / "release/sandbox"
TRIPLE = "aarch64-unknown-linux-musl"


def cargo(
    command: str,
    *args: str,
    package: str = "sandbox",
    plan: dict[str, object] | None = None,
    extra: dict[str, str] | None = None,
) -> None:
    workspace = ROOT / "apps/sandbox"
    env = runtime_path_env()
    for tool in ("cargo", "rustc", "rustdoc"):
        env[tool.upper()] = subprocess.check_output(
            ["rustup", "which", tool],
            cwd=workspace,
            env=env,
            text=True,
        ).strip()
    if extra is not None:
        env.update(extra)
    _ = subprocess.run(
        [env["CARGO"], command, "--locked", "--package", package, "--target-dir", TARGET, *args],
        input=json.dumps(plan).encode() if plan is not None else None,
        env=env,
        cwd=workspace,
        check=True,
    )


@cache
def sandbox_binary() -> Path:
    cargo("build", "--release")
    return SANDBOX_BINARY
