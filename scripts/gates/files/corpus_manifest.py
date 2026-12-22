"""Validate the upstream mirror and the full platform registry. Use --offline for local runs."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from core.files.types import FILE_TYPE_REGISTRY, FileCategory, extensions_for
from scripts.generate.corpus_manifest import GENERATED_PATH, corpus_reader_paths, generate
from scripts.testing.corpus import example_tree
from tests.core.files.corpus.decoders import check_decoder
from tests.core.files.corpus.manifest import (
    CORPUS,
    LOCAL_CORPUS,
    READER_REMOTE_PATHS,
    UPSTREAM_CORPUS,
    UPSTREAM_PATHS,
    local_examples,
    missing_positive_extensions,
)


async def check(*, offline: bool, read: bool, report: Path | None) -> list[str]:
    errors: list[str] = []
    if UPSTREAM_PATHS != READER_REMOTE_PATHS or len(UPSTREAM_PATHS) != len(UPSTREAM_CORPUS):
        errors.append("Upstream manifest paths are out of sync")
    if missing := missing_positive_extensions():
        errors.append(f"Missing non-empty positive examples: {missing}")
    vision = extensions_for(FileCategory.IMAGE, FileCategory.PDF)
    for entry in CORPUS:
        if not entry.path.is_file():
            errors.append(f"Missing {entry.path}")
        elif entry.uses_vision_llm and entry.path.suffix.lower() not in vision:
            errors.append(f"Invalid Vision sample: {entry.relative_path}")
    if errors:
        return errors

    # The generator checks the live GitHub tree by default. Offline uses its pinned copy.
    paths = sorted(READER_REMOTE_PATHS) if offline else corpus_reader_paths(example_tree())
    if generate(paths) != GENERATED_PATH.read_text(encoding="utf-8"):
        errors.append("manifest_generated.py is stale. Run make sync-example-docs and regenerate.")
    if read or report is not None:
        examples = local_examples()
        rows: list[str] = []
        for item in sorted(FILE_TYPE_REGISTRY, key=lambda item: (item.category, item.extension)):
            sample = examples[item.extension]
            status = "OK"
            try:
                await check_decoder(item, sample)
            except Exception as exc:
                status = "Ошибка"
                errors.append(f"{sample.path.name}: {type(exc).__name__} {exc}")
            path = sample.path.relative_to(Path(__file__).resolve().parents[3])
            rows.append(f"| `{item.extension}` | {item.category} | `{path}` | {status} |")
        if report is not None:
            report.parent.mkdir(parents=True, exist_ok=True)
            _ = report.write_text(
                "\n".join(
                    [
                        "# Локальная проверка форматов A01",
                        "",
                        f"В реестре {len(FILE_TYPE_REGISTRY)} расширений. Размер набора — {len(CORPUS)} "
                        + f"({len(UPSTREAM_CORPUS)} из Unstructured и {len(LOCAL_CORPUS)} собственных).",
                        "",
                        "Для каждого расширения выбран один непустой положительный пример. "
                        + "Проверяются текст, изображения, извлечение вложений, декодирование аудио и видеодорожек. "
                        + "Проверка проходит без запросов к моделям и без проверки подлинности подписей.",
                        "",
                        "| Формат | Категория | Файл от корня проекта | Результат |",
                        "|---|---|---|---|",
                        *rows,
                        "",
                    ]
                ),
                encoding="utf-8",
            )
    return errors


class _Options(argparse.Namespace):
    offline: bool = False
    read: bool = False
    report: Path | None = None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--offline", action="store_true")
    _ = parser.add_argument(
        "--read", action="store_true", help="Decode one example per registered extension"
    )
    _ = parser.add_argument("--report", type=Path, help="Write the decoder results in Markdown")
    args = parser.parse_args(namespace=_Options())
    errors = asyncio.run(check(offline=args.offline, read=args.read, report=args.report))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Corpus OK ({len(CORPUS)} files, {len(FILE_TYPE_REGISTRY)} formats)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
