"""Each direct requirement belongs to one group. Consumers include its owner."""

import json
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[2]


def test_python_dependencies_have_one_owner() -> None:
    manifest = ROOT / "pyproject.toml"
    config = tomllib.loads(manifest.read_text())
    groups = {"project": config["project"]["dependencies"], **config["dependency-groups"]}
    owners: dict[str, list[str]] = {}
    for group, entries in groups.items():
        for entry in entries:
            if isinstance(entry, str):
                name = canonicalize_name(Requirement(entry).name)
                owners.setdefault(name, []).append(group)
    assert not {name: groups for name, groups in owners.items() if len(groups) > 1}


def test_playwright_uses_one_browser_revision_set() -> None:
    python_lock = tomllib.loads((ROOT / "uv.lock").read_text())
    node_lock = json.loads((ROOT / "package-lock.json").read_text())
    python_versions = {pkg["version"] for pkg in python_lock["package"] if pkg["name"] == "playwright"}
    node_versions = {
        pkg["version"] for path, pkg in node_lock["packages"].items() if path.endswith("node_modules/playwright-core")
    }
    assert python_versions == node_versions
    assert len(python_versions) == 1
