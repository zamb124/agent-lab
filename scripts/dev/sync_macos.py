"""Install the locked Apple Silicon environment, including native free-threaded ONNX Runtime."""

import fcntl
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from core.python_runtime import require_free_threading
from scripts.gates.repo.ft_wheels import has_compatible_wheel, locked_packages

ROOT = Path(__file__).resolve().parents[2]
# Upstream release v1.32.0. Verify the tag before executing its build scripts.
ORT_COMMIT = "fab30a46491a40f5e4c968b80e8a59acbbb91b53"


def run(*args: str) -> None:
    _ = subprocess.run(args, check=True)


def build_wheel(version: str, wheel: Path) -> None:
    if not shutil.which("cmake"):
        raise RuntimeError("Install CMake to build ONNX Runtime for macOS arm64")
    with tempfile.TemporaryDirectory(dir=wheel.parent) as workspace:
        source = Path(workspace) / "source"
        run(
            "git", "clone", "--depth=1", "--filter=blob:none", "--no-checkout",
            "--branch", f"v{version}", "https://github.com/microsoft/onnxruntime.git", str(source),
        )
        git = ("git", "-C", str(source))
        if subprocess.check_output((*git, "rev-parse", "HEAD"), text=True).strip() != ORT_COMMIT:
            raise RuntimeError(f"Review the ONNX Runtime v{version} source pin before building")
        run(
            *git, "sparse-checkout", "set", "--no-cone", "/*", "!/onnxruntime/test/testdata/",
            "!/onnxruntime/test/python/testdata/", "!/js/", "!/java/", "!/csharp/", "!/docs/",
            "/docs/python/", "/docs/Privacy.md",
        )
        run(*git, "checkout")
        build = Path(workspace) / "build"
        run(
            "uv", "run", "--no-sync", "--with", "ninja==1.13.2", "--with", "wheel==0.48.0",
            "python", str(source / "tools/ci_build/build.py"), "--build_dir", str(build),
            "--config", "Release", "--build_wheel", "--parallel", str(min(os.cpu_count() or 1, 6)),
            "--no_telemetry", "--skip_tests", "--skip_submodule_sync", "--cmake_generator", "Ninja",
            "--cmake_extra_defines", "onnxruntime_BUILD_UNIT_TESTS=OFF", "CMAKE_OSX_ARCHITECTURES=arm64",
            "CMAKE_OSX_DEPLOYMENT_TARGET=14.0", "CMAKE_POLICY_VERSION_MINIMUM=3.5",
        )
        _ = (build / "Release" / "dist" / wheel.name).replace(wheel)


def main() -> None:
    require_free_threading()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise RuntimeError("Expected free-threaded Python on Apple Silicon")
    os.chdir(ROOT)
    _ = os.environ.pop("VIRTUAL_ENV", None)
    packages = locked_packages((ROOT / "uv.lock").read_bytes())
    ort = next(pkg for pkg in packages if pkg["name"] == "onnxruntime")
    version = ort["version"]
    abi = f"cp{sys.version_info.major}{sys.version_info.minor}"
    tag = f"{abi}-{abi}t-macosx"
    if has_compatible_wheel(ort):
        run("uv", "sync", "--locked")
        return

    cache = Path(os.environ["PLATFORM_RUNTIME_DIR"]) / "wheels"
    cache.mkdir(parents=True, exist_ok=True)
    wheel = cache / f"onnxruntime-{version}-{tag}_14_0_arm64.whl"
    with (cache / ".onnxruntime.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # uv validates wheel availability even when the distribution is already installed.
        sync = ("uv", "sync", "--locked", "--no-install-package", "onnxruntime")
        if subprocess.run((*sync, "--check", "--inexact", "--quiet")).returncode:
            run(*sync)
        if not wheel.exists():
            build_wheel(version, wheel)
        python = Path(os.environ.get("UV_PROJECT_ENVIRONMENT", ".venv")) / "bin" / "python"
        run(
            "uv", "pip", "install", "--python", str(python), "--no-index",
            "--find-links", str(cache), f"onnxruntime=={version}",
        )
        run("uv", "pip", "check", "--python", str(python))
        run(str(python), "-c", "import onnxruntime; from core.python_runtime import require_free_threading; require_free_threading()")


if __name__ == "__main__":
    main()
