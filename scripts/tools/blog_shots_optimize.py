"""Оптимизация кадров статей блога: ``tests/ui/shots/out/blog/<slug>/`` → assets.

``python -m scripts.tools.blog_shots_optimize [--slug SLUG] [--width 1600]``

Исходники — per-article shots из ``tests/ui/shots/test_blog_<slug>_shots.py``
(2x PNG ~2880px); результат — PNG шириной ``--width`` (default 1600 — retina
для колонки 760px) в ``apps/frontend/ui/assets/images/blog/<slug>/``. Отсюда
их раздаёт mount ``/static/frontend`` — путь, который подставляет сборка
``scripts.seo.blog_build`` в ``![alt](frame.png)``.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SHOTS_OUT_BLOG = REPO_ROOT / "tests" / "ui" / "shots" / "out" / "blog"
BLOG_ASSETS_DIR = REPO_ROOT / "apps" / "frontend" / "ui" / "assets" / "images" / "blog"


def optimize(slug: str, width: int) -> list[Path]:
    src_dir = SHOTS_OUT_BLOG / slug
    if not src_dir.is_dir():
        raise SystemExit(f"нет кадров статьи: {src_dir} — прогоните tests/ui/shots/test_blog_{slug}_shots.py")
    dst_dir = BLOG_ASSETS_DIR / slug
    dst_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for src in sorted(src_dir.glob("*.png")):
        dst = dst_dir / src.name
        proc = subprocess.run(
            ["sips", "-Z", str(width), "-s", "format", "png", str(src), "--out", str(dst)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            print(f"FAIL {src.name}: {proc.stderr.strip()}", file=sys.stderr)
            continue
        written.append(dst)
        print(f"OK   {slug}/{src.name} -> assets/images/blog/{slug}/{src.name}")
    return written


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slug", type=str, default=None, help="одна статья; без флага — все каталоги в out/blog/")
    parser.add_argument("--width", type=int, default=1600)
    args = parser.parse_args()
    if not SHOTS_OUT_BLOG.is_dir():
        print(f"нет каталога кадров блога: {SHOTS_OUT_BLOG}", file=sys.stderr)
        raise SystemExit(1)
    slugs = [args.slug] if args.slug else sorted(p.name for p in SHOTS_OUT_BLOG.iterdir() if p.is_dir())
    if not slugs:
        print(f"пусто: {SHOTS_OUT_BLOG}", file=sys.stderr)
        raise SystemExit(1)
    total = 0
    for slug in slugs:
        total += len(optimize(slug, args.width))
    print(f"\n{total} файлов -> {BLOG_ASSETS_DIR.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
