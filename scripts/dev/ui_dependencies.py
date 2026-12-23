"""Установка меняет node_modules только между сборками и тестами UI."""

import fcntl
import hashlib
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def ui_dependencies(root: Path, *, mobile: bool = False) -> Generator[None]:
    if mobile:
        root = root / "mobile"
    modules = root / "node_modules"
    stamp = modules / ".linnex-ui"
    digest = hashlib.sha256((root / "package-lock.json").read_bytes())
    digest.update((root / "package.json").read_bytes())
    digest.update(subprocess.check_output(
        ["node", "-p", "[process.version,process.platform,process.arch].join('/')"], cwd=root,
    ))
    key = digest.hexdigest()

    def has_tools() -> bool:
        tools = ("cap", "lhci") if mobile else ("tsc", "vitest", "esbuild")
        if mobile and not (modules / "appium-webdriveragent/WebDriverAgent.xcodeproj/project.pbxproj").is_file():
            return False
        return all((modules / ".bin" / tool).is_file() for tool in tools)

    def ready() -> bool:
        return stamp.is_file() and stamp.read_text() == key and has_tools()

    # Преобразование flock из общей в исключительную блокировку не атомарно.
    with (root / "package-lock.json").open("rb") as lock:
        while True:
            fcntl.flock(lock, fcntl.LOCK_SH)
            if ready():
                break
            fcntl.flock(lock, fcntl.LOCK_UN)
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not ready():
                stamp.unlink(missing_ok=True)
                flags = ["--ignore-scripts"] if mobile else []
                _ = subprocess.run(["npm", "ci", "--include=dev", "--loglevel=error", *flags], cwd=root, check=True)
                if not has_tools():
                    raise RuntimeError("Incomplete UI installation")
                _ = stamp.write_text(key)
        yield


if __name__ == "__main__":
    project = Path(__file__).resolve().parents[2]
    prepare_mobile = sys.argv[1:] == ["--mobile"]
    with ui_dependencies(project, mobile=prepare_mobile):
        if not prepare_mobile:
            raise SystemExit(subprocess.call(sys.argv[1:], cwd=project))
