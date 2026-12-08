"""Бессмысленные имена `new_`, `old_`, `temp_`, `tmp_` в объявлениях кода платформы (main.mdc § Запреты 6).

Python (`apps/`, `core/`, `sdk/`, `scripts/`, `tests/`) — AST: функции, классы, параметры, переменные,
поля, присваиваемые атрибуты и алиасы импорта. Вызов чужого API (`asyncio.new_event_loop()`)
объявлением не считается.

TypeScript (`apps/`, `core/`, `tests/`) — идентификаторы кода после вырезания строк и комментариев.
Чтение свойства после точки (`event.newState`) — чужой контракт, а не объявление. `*.d.ts` описывают
внешние API и не проверяются.

В `tests/` и `scripts/` имена внешних спек остаются по спеке (main.mdc § Именование): фикстуры pytest,
методы фейков Playwright `Browser`/`BrowserContext`, колонки статистики Postgres `pg_stat_*`.

TS-классификация `_TS_WIRE_CONTRACT_NAMES` — поля serde-контракта с Rust-стороной desktop IPC:
переименование сломает проводной протокол, а в diff-контексте `old_text`/`new_text` и есть
осмысленные имена (содержимое до/после правки). Классификация точечная: (путь, имя).
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

_PY_ROOTS = ("apps", "core", "sdk", "scripts", "tests")
_TS_ROOTS = ("apps", "core", "tests")
_SKIP_PARTS = frozenset({"__pycache__", "node_modules", "vendor", "ui-dist", "embed-dist", "dist"})
_PY_NAME = re.compile(r"^_*(?:new|old|temp|tmp)(?:_|$)")
_PY_CLASS = re.compile(r"^_*(?:New|Old|Temp|Tmp)[A-Z]")
_EXTERNAL_SPEC_ROOTS = ("tests/", "scripts/")
_EXTERNAL_SPEC_NAMES = frozenset({
    ("параметр", "tmp_path"),
    ("параметр", "tmp_path_factory"),
    ("параметр", "temp_blks_written"),
    ("функция", "new_page"),
    ("функция", "new_context"),
    ("переменная", "temp_blks_written"),
    ("переменная", "temp_files"),
    ("переменная", "temp_bytes"),
})
_TS_NAME = re.compile(r"(?<![\w$.])_*(?:(?:new|old|temp|tmp)[A-Z_][\w$]*|old|temp|tmp)(?![\w$])")

# Точечная классификация проводных контрактов: (суффикс пути, имя) — поле зеркалит
# serde-структуру Rust-стороны (`desktop/crates/linnex-core/src/local_tools.rs`),
# переименование ломает desktop IPC, а сами имена в diff-контексте осмыслены.
_TS_WIRE_CONTRACT_NAMES = frozenset({
    ("core/frontend/static/lib/utils/desktop-ipc/Preview.ts", "old_text"),
    ("core/frontend/static/lib/utils/desktop-ipc/Preview.ts", "new_text"),
})


def _py_declarations(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.lineno, "функция", node.name
            args = node.args
            extra = [arg for arg in (args.vararg, args.kwarg) if arg is not None]
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, *extra]:
                yield arg.lineno, "параметр", arg.arg
        elif isinstance(node, ast.Lambda):
            for arg in node.args.args:
                yield arg.lineno, "параметр", arg.arg
        elif isinstance(node, ast.ClassDef):
            if _PY_CLASS.match(node.name):
                yield node.lineno, "класс", node.name
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            yield node.lineno, "переменная", node.id
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            yield node.lineno, "атрибут", node.attr
        elif isinstance(node, ast.alias) and node.asname is not None:
            yield node.lineno, "алиас импорта", node.asname
        elif isinstance(node, ast.ExceptHandler) and node.name is not None:
            yield node.lineno, "переменная", node.name


def python_errors(label: str, source: str) -> list[str]:
    tree = ast.parse(source, filename=label)
    errors: set[str] = set()
    external_spec_allowed = label.startswith(_EXTERNAL_SPEC_ROOTS)
    for line, kind, name in _py_declarations(tree):
        if name.startswith("__") and name.endswith("__"):
            continue
        if external_spec_allowed and (kind, name) in _EXTERNAL_SPEC_NAMES:
            continue
        if kind == "класс" or _PY_NAME.match(name):
            errors.add(f"{label}:{line}: {kind} '{name}' — назови по смыслу (main.mdc § Запреты 6)")
    return sorted(errors, key=lambda error: (int(error.split(":")[1]), error))


def _ts_code(source: str) -> str:
    """Код TS без строк и комментариев: вырезанное заменяется пробелами, переводы строк остаются."""
    chars = list(source)
    size = len(source)

    def blank(start: int, end: int) -> None:
        for index in range(start, min(end, size)):
            if chars[index] != "\n":
                chars[index] = " "

    template_braces: list[int] = []
    in_template = False
    index = 0
    while index < size:
        char = source[index]
        if in_template:
            if char == "\\":
                blank(index, index + 2)
                index += 2
            elif char == "`":
                blank(index, index + 1)
                index += 1
                in_template = False
            elif source.startswith("${", index):
                blank(index, index + 2)
                index += 2
                template_braces.append(0)
                in_template = False
            else:
                blank(index, index + 1)
                index += 1
            continue
        if source.startswith("//", index):
            end = source.find("\n", index)
            end = size if end == -1 else end
            blank(index, end)
            index = end
        elif source.startswith("/*", index):
            end = source.find("*/", index + 2)
            end = size if end == -1 else end + 2
            blank(index, end)
            index = end
        elif char in "'\"":
            end = index + 1
            while end < size and source[end] not in (char, "\n"):
                end += 2 if source[end] == "\\" else 1
            blank(index, end + 1)
            index = end + 1
        elif char == "`":
            blank(index, index + 1)
            index += 1
            in_template = True
        else:
            if template_braces and char == "{":
                template_braces[-1] += 1
            elif template_braces and char == "}":
                if template_braces[-1] == 0:
                    _ = template_braces.pop()
                    blank(index, index + 1)
                    in_template = True
                else:
                    template_braces[-1] -= 1
            index += 1
    return "".join(chars)


def ts_errors(label: str, source: str) -> list[str]:
    code = _ts_code(source)
    errors: list[str] = []
    seen: set[tuple[int, str]] = set()
    for match in _TS_NAME.finditer(code):
        line = code.count("\n", 0, match.start()) + 1
        key = (line, match.group(0))
        if key in seen:
            continue
        if (label, match.group(0).lstrip("_")) in _TS_WIRE_CONTRACT_NAMES:
            continue
        seen.add(key)
        errors.append(f"{label}:{line}: имя '{match.group(0)}' — назови по смыслу (main.mdc § Запреты 6)")
    return errors


def _files(root: Path, tops: tuple[str, ...], suffix: str) -> Iterator[Path]:
    for top in tops:
        for path in sorted((root / top).rglob(f"*{suffix}")):
            if _SKIP_PARTS & set(path.parts) or path.name.endswith(".d.ts"):
                continue
            yield path


def collect_errors(language: str, root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    if language == "python":
        for path in _files(root, _PY_ROOTS, ".py"):
            errors.extend(python_errors(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")))
    elif language == "ts":
        for path in _files(root, _TS_ROOTS, ".ts"):
            errors.extend(ts_errors(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")))
    else:
        raise ValueError(f"unknown language {language!r}: expected python or ts")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: python -m scripts.gates.repo.meaningless_names python|ts")
    language = argv[0]
    return report(f"meaningless_names[{language}]", collect_errors(language))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
