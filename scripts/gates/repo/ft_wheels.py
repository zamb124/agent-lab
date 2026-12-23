"""Detect locked distributions that must be built for this free-threaded interpreter."""

import tomllib
from functools import cache
from pathlib import Path
from sys import argv
from typing import NotRequired, Protocol, TypedDict
from urllib.parse import urlsplit

from packaging.requirements import Requirement
from packaging.tags import Tag, sys_tags
from packaging.utils import parse_wheel_filename

from core.imports import module_sdk
from core.python_runtime import require_free_threading


class _Package(TypedDict):
    name: str
    version: str
    source: dict[str, str]
    wheels: NotRequired[list[dict[str, str]]]
    sdist: NotRequired[dict[str, str]]


@cache
def _runtime_tags() -> frozenset[Tag]:
    return frozenset(sys_tags())


def has_compatible_wheel(package: _Package) -> bool:
    return any(
        _runtime_tags().intersection(parse_wheel_filename(Path(urlsplit(wheel["url"]).path).name)[3])
        for wheel in package.get("wheels", [])
    )


class _Lock(TypedDict):
    package: list[_Package]


class _LockReader(Protocol):
    def loads(self, data: str, /) -> _Lock: ...


def locked_packages(lock: bytes) -> list[_Package]:
    return module_sdk(tomllib, _LockReader).loads(lock.decode())["package"]


def source_pins(export: str, lock: bytes) -> list[str]:
    """Keep only active, exact pins with no compatible wheel. Never trust an unpinned archive."""
    packages = {
        (p["name"], p["version"]): p
        for p in locked_packages(lock)
        if "registry" in p["source"]
    }
    sources: list[str] = []
    for line in export.replace("\\\n", "").splitlines():
        pin = line.partition(" --hash=")[0].strip()
        requirement = Requirement(pin)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        version, = requirement.specifier
        if version.operator != "==":
            raise ValueError(f"Expected exact pin for {pin}")
        package = packages[requirement.name, version.version]
        if has_compatible_wheel(package):
            continue
        if "sdist" not in package:
            raise ValueError(f"No compatible wheel or source for {pin}")
        digest = package["sdist"]["hash"]
        if f"--hash={digest}" not in line.split():
            raise ValueError(f"Missing locked source hash for {pin}")
        sources.append(f"{pin} --hash={digest}")
    return sources


if __name__ == "__main__":
    require_free_threading()
    for source in source_pins(Path(argv[1]).read_text(), Path("uv.lock").read_bytes()):
        print(source)
