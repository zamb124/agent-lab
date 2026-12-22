"""Скачивает example-docs из Unstructured-IO/unstructured в tests/core/files/example-docs/.

Использует GitHub Git Trees API (без токена, публичный репозиторий).
Идемпотентен: пропускает уже скачанные файлы с совпадающим размером.

Все blobs (включая >5 MB для Git LFS) сохраняются в tests/core/files/example-docs/.

Запуск:
    uv run python -m scripts.generate.example_docs
    uv run python -m scripts.generate.example_docs --force
    make sync-example-docs
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx2
from pydantic import BaseModel

REPO = "Unstructured-IO/unstructured"
BRANCH = "main"
EXAMPLE_DOCS_PREFIX = "example-docs/"
BASE_API = "https://api.github.com"
RAW_BASE = "https://raw.githubusercontent.com"

REPO_ROOT = Path(__file__).parents[2]
CORPUS_DIR = REPO_ROOT / "tests" / "core" / "files" / "example-docs"


class TreeItem(BaseModel):
    path: str
    type: str
    size: int | None = None


class GitHubTree(BaseModel):
    tree: list[TreeItem]
    truncated: bool


def fetch_example_tree() -> dict[str, int]:
    """Read all example-docs paths and sizes from one complete upstream tree."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    url = f"{BASE_API}/repos/{REPO}/git/trees/{BRANCH}?recursive=1"
    with httpx2.Client(headers=headers, timeout=60.0, follow_redirects=True) as client:
        response = client.get(url)
        _ = response.raise_for_status()
        tree = GitHubTree.model_validate_json(response.content, strict=True)
    if tree.truncated:
        raise ValueError("Incomplete GitHub tree")
    result: dict[str, int] = {}
    for item in tree.tree:
        if item.type != "blob" or not item.path.startswith(EXAMPLE_DOCS_PREFIX):
            continue
        rel = item.path.removeprefix(EXAMPLE_DOCS_PREFIX)
        if not rel or ".." in Path(rel).parts or Path(rel).is_absolute() or rel in result:
            raise ValueError(f"Invalid example-docs path: {item.path}")
        if item.size is None or item.size < 0:
            raise ValueError(f"Invalid GitHub blob size: {item.path}")
        result[rel] = item.size
    if not result:
        raise ValueError("Empty example-docs tree")
    return result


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

    missing: list[str] = []
    tree = fetch_example_tree()
    print(f"Найдено {len(tree)} файлов в example-docs/")
    with httpx2.Client(follow_redirects=True) as client:
        downloaded = skipped = 0
        for rel, size in tree.items():
            dest = CORPUS_DIR / rel
            dest.parent.mkdir(parents=True, exist_ok=True)

            if dest.exists() and not force and dest.stat().st_size == size:
                skipped += 1
                continue

            size_mb = size / 1024 / 1024
            label = f"{size_mb:.1f} MB" if size_mb >= 1 else f"{size} B"
            print(f"  [{label:>10}] {rel}")
            data = _download_blob(client, EXAMPLE_DOCS_PREFIX + rel)
            if len(data) != size:
                raise RuntimeError(f"Размер {rel} не совпал: GitHub={size}, downloaded={len(data)}")
            _ = dest.write_bytes(data)
            downloaded += 1
            time.sleep(0.05)

        for rel, expected in tree.items():
            dest = CORPUS_DIR / rel
            if not dest.exists():
                missing.append(rel)
                continue
            actual = dest.stat().st_size
            if actual != expected:
                missing.append(f"{rel} (size {actual} != {expected})")

    print(f"\nГотово: скачано {downloaded}, пропущено {skipped}.")
    print(f"Корпус: {CORPUS_DIR}")
    if missing:
        print("Отсутствуют или размер не совпал:", file=sys.stderr)
        for path in missing[:20]:
            print(f"  - {path}", file=sys.stderr)
        if len(missing) > 20:
            print(f"  ... ещё {len(missing) - 20}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
