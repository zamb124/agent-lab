"""Скачивает example-docs из Unstructured-IO/unstructured в tests/core/files/example-docs/.

Проверяет содержимое по идентификаторам файлов в текущей ревизии Git.
При проверке загружается только дерево без файлов и истории.

Все blobs (включая >5 MB для Git LFS) сохраняются в tests/core/files/example-docs/.

Запуск:
    uv run python -m scripts.generate.example_docs
    uv run python -m scripts.generate.example_docs --force
    make sync-example-docs
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx2
from pydantic import BaseModel

REPO = "Unstructured-IO/unstructured"
BRANCH = "main"
EXAMPLE_DOCS_PREFIX = "example-docs/"
RAW_BASE = "https://raw.githubusercontent.com"

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = REPO_ROOT / "tests" / "core" / "files" / "example-docs"


class TreeEntry(BaseModel):
    path: str
    type: str
    mode: str
    sha: str


class GitTree(BaseModel):
    truncated: bool
    tree: list[TreeEntry]


def _git_tree() -> list[TreeEntry]:
    """Read the public branch without checking out files or running Git LFS."""
    with tempfile.TemporaryDirectory(prefix="example-docs-") as directory:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        _ = subprocess.run(
            ["git", "-c", "credential.helper=", "clone", "--quiet", "--bare", "--filter=blob:none",
             "--depth=1", "--single-branch", "--no-tags", f"--branch={BRANCH}",
             f"https://github.com/{REPO}.git", directory],
            check=True, timeout=60, env=env,
        )
        tree = subprocess.check_output(
            ["git", "ls-tree", "-rz", f"HEAD:{EXAMPLE_DOCS_PREFIX.rstrip('/')}"],
            cwd=directory, timeout=10, env=env,
        )
    if not tree.endswith(b"\0"):
        raise ValueError("Empty or incomplete example-docs tree")
    entries: list[TreeEntry] = []
    for record in tree.removesuffix(b"\0").split(b"\0"):
        meta, name = record.decode().split("\t", 1)
        mode, kind, oid = meta.split()
        entries.append(TreeEntry(path=EXAMPLE_DOCS_PREFIX + name, type=kind, mode=mode, sha=oid))
    return entries


def example_blobs(entries: list[TreeEntry]) -> dict[str, str]:
    blobs: dict[str, str] = {}
    for entry in entries:
        if not entry.path.startswith(EXAMPLE_DOCS_PREFIX) or entry.type == "tree":
            continue
        name = entry.path.removeprefix(EXAMPLE_DOCS_PREFIX)
        path = Path(name)
        if (entry.mode not in {"100644", "100755"} or entry.type != "blob" or not path.parts or name in blobs
                or not re.fullmatch(r"[a-f0-9]{40}", entry.sha) or "\0" in name
                or path.is_absolute() or ".." in path.parts or path.as_posix() != name):
            raise ValueError(f"Invalid example-docs entry: {name}")
        blobs[name] = entry.sha
    if not blobs:
        raise ValueError("Empty example-docs tree")
    return blobs


def _upstream_blobs() -> dict[str, str]:
    # One metadata request instead of cloning on every run. Git is the live
    # fallback for a network failure, API rate limit or a truncated listing.
    url = f"https://api.github.com/repos/{REPO}/git/trees/{BRANCH}?recursive=1"
    try:
        response = httpx2.get(url, timeout=10.0, trust_env=False)
        _ = response.raise_for_status()
    except httpx2.HTTPError as error:
        print(f"GitHub tree request failed ({type(error).__name__}), using git", file=sys.stderr)
    else:
        tree = GitTree.model_validate_json(response.content, strict=True)
        if not tree.truncated:
            return example_blobs(tree.tree)
    return example_blobs(_git_tree())


def matching_sizes(directory: Path, blobs: dict[str, str]) -> dict[str, int]:
    """Git blob IDs bind both length and content. Hash actual files, including LFS checkouts."""
    sizes: dict[str, int] = {}
    for name in blobs:
        path = directory / name
        if not path.is_relative_to(directory) or path.resolve() != path:
            raise ValueError(f"Invalid local example-docs path: {name}")
        if path.is_file():
            sizes[name] = path.stat().st_size
    if not sizes:
        return {}
    hashes = subprocess.check_output(
        ["git", "hash-object", "--no-filters", "--", *sizes], cwd=directory, text=True, timeout=30,
    ).splitlines()
    return {name: sizes[name] for name, oid in zip(sizes, hashes, strict=True) if oid == blobs[name]}


def fetch_example_tree() -> dict[str, int]:
    blobs = _upstream_blobs()
    sizes = matching_sizes(CORPUS_DIR, blobs)
    if mismatch := blobs.keys() - sizes.keys():
        raise ValueError(f"Run make sync-example-docs. Missing or changed files: {sorted(mismatch)[:20]}")
    return sizes


def _download_blob(client: httpx2.Client, path_in_repo: str) -> bytes:
    url = f"{RAW_BASE}/{REPO}/{BRANCH}/{path_in_repo}"
    for attempt in range(3):
        try:
            resp = client.get(url, timeout=300.0)
            _ = resp.raise_for_status()
            return resp.content
        except httpx2.HTTPStatusError:
            if attempt == 2:
                raise
            backoff_seconds = 1.0 if attempt == 0 else 2.0
            time.sleep(backoff_seconds)
    raise RuntimeError("unreachable")


def _parse_force(argv: list[str] | None) -> bool:
    return bool(argv and "--force" in argv)


def main(argv: list[str] | None = None) -> int:
    force = _parse_force(argv)

    CORPUS_DIR.mkdir(parents=True, exist_ok=True)

    blobs = _upstream_blobs()
    matched = matching_sizes(CORPUS_DIR, blobs)
    if force:
        matched.clear()
    print(f"Найдено {len(blobs)} файлов в example-docs/")
    with httpx2.Client(follow_redirects=True) as client:
        for rel, oid in blobs.items():
            if rel in matched:
                continue
            dest = CORPUS_DIR / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            print(f"  {rel}")
            data = _download_blob(client, EXAMPLE_DOCS_PREFIX + rel)
            actual = subprocess.check_output(["git", "hash-object", "--stdin"], input=data, timeout=30)
            if actual.decode().strip() != oid:
                raise RuntimeError(f"Содержимое {rel} не совпало с деревом Git")
            _ = dest.write_bytes(data)
            time.sleep(0.05)

    missing = sorted(blobs.keys() - matching_sizes(CORPUS_DIR, blobs).keys())
    print(f"\nГотово: скачано {len(blobs) - len(matched)}, пропущено {len(matched)}.")
    print(f"Корпус: {CORPUS_DIR}")
    if missing:
        print("Файлы отсутствуют или содержимое не совпало:", file=sys.stderr)
        for path in missing[:20]:
            print(f"  - {path}", file=sys.stderr)
        if len(missing) > 20:
            print(f"  ... ещё {len(missing) - 20}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
