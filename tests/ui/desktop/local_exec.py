"""Python-исполнитель контракта desktop local tools поверх реальной temp-папки.

Playwright-страница не имеет доступа к ФС, поэтому скриншот-harness исполняет
инструменты здесь — через ``page.expose_function``. Семантика зеркалит Rust-ядро
(``desktop/src-tauri/src/local_tools.rs``): та же нумерация строк, те же суффиксы
обрезания, тот же jail (выход за пределы workspace заблокирован), те же skip-list
и unified diff для карточек подтверждения. Это не имитация: файлы читаются и
изменяются по-настоящему, поэтому сценарии показывают реальное поведение продукта.
"""

from __future__ import annotations

import difflib
import fnmatch
import os
import subprocess
from pathlib import Path

MAX_READ_BYTES = 256 * 1024
MAX_ENTRIES = 2000
SHELL_TIMEOUT_SECONDS = 30
_SKIP_DIRS = {"node_modules", ".git", "target", "__pycache__"}


class JailError(Exception):
    """Попытка выхода за пределы рабочей папки."""


class LocalWorkspaceExecutor:
    """Исполняет local_* инструменты в реальной папке с семантикой Rust-ядра."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _resolve(self, path: str) -> Path:
        """Jail: относительные пути — от корня workspace, выход за пределы запрещён."""
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = Path(os.path.realpath(str(candidate)))
        root_real = Path(os.path.realpath(str(self.root)))
        if resolved != root_real and root_real not in resolved.parents:
            raise JailError(f"путь вне рабочей папки заблокирован: {path}")
        return resolved

    def execute(self, name: str, args: dict) -> dict:
        """Возвращает результат в wire-форме клиентского моста."""
        try:
            handler = getattr(self, f"_tool_{name}", None)
            if handler is None:
                return {"content": f"неизвестный инструмент: {name}", "is_error": True, "files": []}
            content = handler(args)
            return {"content": content, "is_error": False, "files": []}
        except JailError as exc:
            return {"content": str(exc), "is_error": True, "files": []}
        except Exception as exc:  # noqa: BLE001 — wire-контракт: ошибка уезжает агенту текстом
            return {"content": f"{type(exc).__name__}: {exc}", "is_error": True, "files": []}

    # ---------- чтение ----------

    def _decode(self, raw: bytes) -> str:
        if raw.startswith(b"\xef\xbb\xbf"):
            return raw[3:].decode("utf-8", errors="replace")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("cp1251", errors="replace")

    def _tool_local_read(self, args: dict) -> str:
        path = self._resolve(str(args.get("path", "")))
        if path.is_dir():
            raise ValueError(f"path is a directory, use local_list_dir: {args.get('path')}")
        raw = path.read_bytes()[: MAX_READ_BYTES + 1]
        truncated_bytes = len(raw) > MAX_READ_BYTES
        raw = raw[:MAX_READ_BYTES]
        text = self._decode(raw)
        if "\x00" in text:
            raise ValueError("file looks binary; use local_upload_file to pass it to platform tools")
        lines = text.splitlines()
        total = len(lines)
        offset = max(1, int(args.get("offset", 1)))
        limit = int(args.get("limit", 400))
        start = min(offset - 1, total)
        end = total if limit == 0 else min(start + limit, total)
        out = "".join(f"{start + idx + 1:>6} {line}\n" for idx, line in enumerate(lines[start:end]))
        if end < total or truncated_bytes:
            out += f"\n[показаны строки {start + 1}–{end} из {total}]"
        return out

    # ---------- запись и правка ----------

    def _diff(self, old: str, new: str, path: str) -> str:
        return "".join(
            difflib.unified_diff(
                old.splitlines(keepends=True),
                new.splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )

    def _tool_local_write(self, args: dict) -> str:
        path = self._resolve(str(args.get("path", "")))
        content = str(args.get("content", ""))
        old = self._decode(path.read_bytes()) if path.is_file() else ""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        diff = self._diff(old, content, str(args.get("path", "")))
        verb = "обновлён" if old else "создан"
        return f"файл {verb}: {args.get('path')}\n{diff}"

    def _tool_local_edit(self, args: dict) -> str:
        path = self._resolve(str(args.get("path", "")))
        old_text = self._decode(path.read_bytes())
        old_chunk = str(args.get("old_string", ""))
        new_chunk = str(args.get("new_string", ""))
        occurrences = old_text.count(old_chunk)
        if occurrences == 0:
            raise ValueError("old_string не найден в файле")
        if occurrences > 1 and not args.get("replace_all", False):
            raise ValueError(f"old_string встречается {occurrences} раза — уточните или replace_all")
        replaced = old_text.replace(old_chunk, new_chunk) if args.get("replace_all") else old_text.replace(old_chunk, new_chunk, 1)
        path.write_text(replaced, encoding="utf-8")
        return f"файл изменён: {args.get('path')}\n{self._diff(old_text, replaced, str(args.get('path', '')))}"

    # ---------- навигация ----------

    def _tool_local_list_dir(self, args: dict) -> str:
        path = self._resolve(str(args.get("path", ".")))
        if not path.is_dir():
            raise ValueError(f"not a directory: {args.get('path')}")
        depth = max(1, int(args.get("depth", 2)))
        include_hidden = bool(args.get("include_hidden", False))
        entries: list[str] = []

        def collect(root: Path, current: Path, level: int) -> None:
            if len(entries) > MAX_ENTRIES:
                return
            for item in sorted(current.iterdir()):
                name = item.name
                if not include_hidden and name.startswith("."):
                    continue
                if name in _SKIP_DIRS:
                    continue
                rel = item.relative_to(root).as_posix()
                if item.is_dir():
                    entries.append(f"{rel}/")
                    if level < depth:
                        collect(root, item, level + 1)
                else:
                    entries.append(f"{rel} ({item.stat().st_size} b)")
                if len(entries) > MAX_ENTRIES:
                    break

        collect(path, path, 1)
        entries.sort()
        if len(entries) > MAX_ENTRIES:
            entries = entries[:MAX_ENTRIES]
            entries.append(f"[обрезано до {MAX_ENTRIES} записей]")
        return "\n".join(entries)

    def _tool_local_glob(self, args: dict) -> str:
        pattern = str(args.get("pattern", "**/*"))
        limit = min(int(args.get("limit", 200)), MAX_ENTRIES)
        base = self._resolve(str(args.get("path", ".")))
        matches: list[tuple[float, str]] = []
        for item in base.rglob("*"):
            rel = item.relative_to(base).as_posix()
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(item.name, pattern):
                try:
                    matches.append((item.stat().st_mtime, rel))
                except OSError:
                    continue
            if len(matches) >= MAX_ENTRIES:
                break
        matches.sort(key=lambda m: -m[0])
        lines = [rel for _, rel in matches[:limit]]
        if len(matches) > limit:
            lines.append(f"[ещё {len(matches) - limit} совпадений]")
        return "\n".join(lines) if lines else "совпадений нет"

    def _tool_local_grep(self, args: dict) -> str:
        import re as _re

        pattern = str(args.get("pattern", ""))
        base = self._resolve(str(args.get("path", ".")))
        limit = min(int(args.get("limit", 100)), MAX_ENTRIES)
        regex = _re.compile(pattern if args.get("regex") else _re.escape(pattern))
        hits: list[str] = []
        files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file())
        for item in files:
            if any(part in _SKIP_DIRS for part in item.parts):
                continue
            try:
                text = self._decode(item.read_bytes()[:MAX_READ_BYTES])
            except OSError:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    rel = item.relative_to(self.root).as_posix() if self.root in item.parents else item.name
                    hits.append(f"{rel}:{lineno}: {line.strip()[:200]}")
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break
        return "\n".join(hits) if hits else "совпадений нет"

    # ---------- shell и файловые операции ----------

    def _tool_local_shell(self, args: dict) -> str:
        command = str(args.get("command", ""))
        completed = subprocess.run(
            command,
            shell=True,
            cwd=str(self.root),
            capture_output=True,
            timeout=int(args.get("timeout", SHELL_TIMEOUT_SECONDS)),
            env={**os.environ, "HTTP_PROXY": "", "HTTPS_PROXY": "", "http_proxy": "", "https_proxy": ""},
            check=False,
        )
        out = completed.stdout.decode("utf-8", errors="replace")
        err = completed.stderr.decode("utf-8", errors="replace")
        parts = []
        if out:
            parts.append(out[:20000])
        if err:
            parts.append(f"[stderr]\n{err[:5000]}")
        parts.append(f"[exit code: {completed.returncode}]")
        return "\n".join(parts)

    def _tool_local_mkdir(self, args: dict) -> str:
        path = self._resolve(str(args.get("path", "")))
        path.mkdir(parents=True, exist_ok=True)
        return f"папка создана: {args.get('path')}"

    def _tool_local_delete(self, args: dict) -> str:
        import shutil

        path = self._resolve(str(args.get("path", "")))
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return f"удалено: {args.get('path')}"

    def _tool_local_move(self, args: dict) -> str:
        import shutil

        src = self._resolve(str(args.get("source", "")))
        dst = self._resolve(str(args.get("destination", "")))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return f"перемещено: {args.get('source')} → {args.get('destination')}"
