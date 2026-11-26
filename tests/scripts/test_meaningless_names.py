"""Проверки гейта scripts/gates/repo/meaningless_names.py."""

from __future__ import annotations

from scripts.gates.repo.meaningless_names import python_errors, ts_errors


def _names(errors: list[str]) -> list[str]:
    return [error.split("'")[1] for error in errors]


def test_python_declarations_are_reported() -> None:
    """Функция, параметр, переменная, поле, атрибут, алиас и класс с new_/old_/temp_/tmp_ — нарушения."""
    source = (
        "import json as tmp_json\n"
        "class NewThing:\n"
        "    old_value: int\n"
        "def new_id(prefix):\n"
        "    return prefix\n"
        "def move(old, *, temp_dir):\n"
        "    self.new_rec = old\n"
        "    for tmp in temp_dir:\n"
        "        pass\n"
    )
    assert _names(python_errors("apps/x/sample.py", source)) == [
        "tmp_json",
        "NewThing",
        "old_value",
        "new_id",
        "old",
        "temp_dir",
        "new_rec",
        "tmp",
    ]


def test_python_foreign_api_and_meaningful_names_are_allowed() -> None:
    """Вызов чужого API, импорт без алиаса, dunder и слова с тем же началом — не нарушения."""
    source = (
        "import asyncio\n"
        "from a2a.utils import new_task\n"
        "class Model:\n"
        "    def __new__(cls):\n"
        "        return super().__new__(cls)\n"
        "loop = asyncio.new_event_loop()\n"
        "task = new_task()\n"
        "newline = temperature = oldest = 1\n"
        "previous_config = current_config = None\n"
    )
    assert python_errors("apps/x/sample.py", source) == []


def test_external_spec_names_are_scoped_to_tests_and_scripts() -> None:
    """Фикстура pytest и метод фейка Playwright разрешены только в tests/ и scripts/ и только своим видом."""
    source = (
        "def test_x(tmp_path):\n"
        "    return tmp_path\n"
        "class FakeBrowser:\n"
        "    async def new_page(self):\n"
        "        tmp_path = 1\n"
        "        return tmp_path\n"
    )
    assert _names(python_errors("tests/x/test_sample.py", source)) == ["tmp_path"]
    assert _names(python_errors("apps/x/sample.py", source)) == ["tmp_path", "new_page", "tmp_path"]


def test_ts_declarations_are_reported() -> None:
    """Переменные, параметры, поля класса, ключи объекта и голые old/tmp — нарушения."""
    source = (
        "const newNode = {};\n"
        "function swap(old: string, value: string) { return [old, value]; }\n"
        "class Panel { declare _newDraft: string; }\n"
        "const entry = { old_value: 1, newValue: 2 };\n"
        "const tmp = document.createElement('div');\n"
    )
    assert _names(ts_errors("apps/x/ui/sample.ts", source)) == [
        "newNode",
        "old",
        "_newDraft",
        "old_value",
        "newValue",
        "tmp",
    ]


def test_ts_strings_comments_and_foreign_reads_are_allowed() -> None:
    """Строки, комментарии, текст шаблона, чтение свойства после точки и оператор new — не нарушения."""
    source = (
        "// newKey в комментарии\n"
        "/* oldRect */\n"
        "const label = 'new_value' in entry ? \"old_value\" : `newX ${entry.newState}`;\n"
        "const map = new Map();\n"
        "const doc = tr.newDoc;\n"
        "const host = this._newHost;\n"
    )
    assert ts_errors("core/frontend/static/lib/sample.ts", source) == []


def test_ts_template_expression_is_code() -> None:
    """Выражение `${...}` внутри шаблона — код: объявленное в нём имя проверяется."""
    source = "const text = `value: ${items.map((newItem) => newItem.id).join(',')}`;\n"
    assert _names(ts_errors("apps/x/ui/sample.ts", source)) == ["newItem"]
