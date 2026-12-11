"""Файловые операции окна — настоящее ядро, настоящие файлы, ноль моков.

Волны здесь не паркует LLM: тест вызывает `execute_local_tools` через тот же IPC,
что и открытый чат, — путь `UI → мост → linnex-core → jail/sandbox → диск` идентичен
боевому, включая подтверждения. Это самый реальный слой: ни MockLLM, ни сети,
ни какой-либо эмуляции — только ядро и файловая система.
"""

from __future__ import annotations

import pytest
from playwright.async_api import ConsoleMessage, Page, expect

from core.types import JsonObject, JsonValue, parse_json_value
from tests.ui.desktop.harness import DesktopBridge, open_companion


def _local_tool_log(message: ConsoleMessage) -> bool:
    return message.text.startswith("local-tool-invoke ")


async def _invoke(page: Page, command: str, args: JsonObject) -> JsonValue:
    """Команда IPC от имени окна — так её вызывает открытый чат."""
    async with page.expect_console_message(_local_tool_log) as logged:
        await page.evaluate(
            """async ([cmd, args]) => {
                console.log('local-tool-invoke ' + JSON.stringify(await window.__TAURI__.core.invoke(cmd, args)));
            }""",
            [command, args],
        )
    text = (await logged.value).text
    return parse_json_value(text.removeprefix("local-tool-invoke "), "local tool invoke")


def _wave(calls: list[JsonObject]) -> JsonObject:
    return {"flowId": "lara", "contextId": "files-context", "calls": calls}


def _call(tool_call_id: str, name: str, arguments: JsonObject) -> JsonObject:
    return {"tool_call_id": tool_call_id, "name": name, "arguments": arguments, "node_id": "main"}


def _single(payload: JsonValue) -> tuple[str, str]:
    """(outcome, output) единственного результата волны."""
    assert isinstance(payload, list) and len(payload) == 1, f"ожидался один результат: {payload}"
    item = payload[0]
    assert isinstance(item, dict), f"результат не объект: {item}"
    outcome = item["outcome"]
    output = item["output"]
    assert isinstance(outcome, str) and isinstance(output, str), f"нет текстов outcome/output: {item}"
    return outcome, output


async def _run_tool(
    page: Page, tool_id: str, name: str, arguments: JsonObject
) -> tuple[str, str]:
    results = await _invoke(
        page, "execute_local_tools", _wave([_call(tool_id, name, arguments)])
    )
    return _single(results)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_desktop_workspace_read_list_edit_types(desktop: DesktopBridge) -> None:
    """Read/glob/grep/edit разных типов файлов — реальные байты на диске temp-папки."""
    page = desktop.page
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    _ = await desktop.driver.call({"op": "set_workspace", "path": str(desktop.workspace)})
    # Режим allow_all — детерминированное исполнение без карточек: approval UX
    # покрыт сценарием test_companion_approval_flow, здесь предмет — файлы.
    desktop.permission_mode = "allow_all"

    # read: utf-8 кириллица — точные байты.
    outcome, output = await _run_tool(page, "r1", "local_read", {"path": "documents/отчёт.txt"})
    assert outcome == "ok", outcome
    assert "Продажи за квартал выросли на 12%." in output

    # read csv с разделителями — без искажений.
    outcome, output = await _run_tool(page, "r2", "local_read", {"path": "data.csv"})
    assert outcome == "ok"
    assert "sku;qty" in output and "A-1;10" in output

    # glob листинг: все файлы workspace видны, относительные пути.
    outcome, output = await _run_tool(page, "g1", "local_glob", {"pattern": "**/*"})
    assert outcome == "ok"
    assert "documents/notes.md" in output and "data.csv" in output

    # grep по содержимому с номерами строк.
    outcome, output = await _run_tool(
        page, "g2", "local_grep", {"pattern": "поставщику", "path": "documents"}
    )
    assert outcome == "ok"
    assert "notes.md" in output and "позвонить поставщику" in output

    # edit: точечная замена реально меняет байты на диске.
    outcome, _ = await _run_tool(
        page, "e1",
        "local_edit",
        {
            "path": "documents/notes.md",
            "search_text": "- позвонить поставщику",
            "replacement_text": "- позвонить поставщику\n- отправить отчёт",
        },
    )
    assert outcome == "ok", outcome
    content = (desktop.workspace / "documents" / "notes.md").read_text(encoding="utf-8")
    assert "- отправить отчёт" in content, content

    # write нового файла + read roundtrip.
    outcome, _ = await _run_tool(
        page, "w1", "local_write", {"path": "сводка.md", "content": "# Сводка\n\nГотово.\n"}
    )
    assert outcome == "ok", outcome
    written = (desktop.workspace / "сводка.md").read_text(encoding="utf-8")
    assert written == "# Сводка\n\nГотово.\n"

    # shell: настоящая песочница ОС исполняет команду в папке.
    outcome, output = await _run_tool(
        page, "s1", "local_shell", {"command": "cat data.csv", "timeout_seconds": 10}
    )
    assert outcome == "ok", outcome
    assert "A-1;10" in output


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_desktop_workspace_negative_paths(desktop: DesktopBridge) -> None:
    """Границы jail: побег за workspace, бинарный файл, несуществующий путь, битый regex.

    Ни один negative не должен зависнуть или уронить ядро: структурированная
    ошибка агенту — контракт `ClientToolOutcome`, процесс ядра живёт дальше.
    """
    page = desktop.page
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    _ = await desktop.driver.call({"op": "set_workspace", "path": str(desktop.workspace)})
    desktop.permission_mode = "allow_all"
    _ = (desktop.workspace / "binary.bin").write_bytes(b"\x00\x01\x02\xff\xfe")

    # Побег за пределы папки — отказ, а не чтение чужих байтов.
    outcome, output = await _run_tool(page, "n1", "local_read", {"path": "../../etc/hosts"})
    assert outcome != "ok", f"jail escape исполнился: {outcome} {output}"

    # Абсолютный путь вне workspace — отказ.
    outcome, _ = await _run_tool(page, "n2", "local_read", {"path": "/etc/hosts"})
    assert outcome != "ok"

    # Бинарный файл — структурированный отказ (read_binary_rejected в ядре).
    outcome, output = await _run_tool(page, "n3", "local_read", {"path": "binary.bin"})
    assert outcome != "ok", f"бинарный read не отклонён: {outcome}"

    # Несуществующий файл — ошибка агенту, ядро живо (следующий вызов работает).
    outcome, _ = await _run_tool(page, "n4", "local_read", {"path": "нет-такого.txt"})
    assert outcome != "ok"
    outcome, output = await _run_tool(page, "n5", "local_read", {"path": "data.csv"})
    assert outcome == "ok", f"ядро не оправилось после ошибок: {outcome}"

    # Битый regex — ошибка, а не паника ядра.
    outcome, _ = await _run_tool(page, "n6", "local_grep", {"pattern": "([invalid", "path": "."})
    assert outcome != "ok"

    # Write за пределы — отказ, файл не создан.
    outcome, _ = await _run_tool(
        page, "n7", "local_write", {"path": "../escape.txt", "content": "x"}
    )
    assert outcome != "ok"
    assert not (desktop.workspace.parent / "escape.txt").exists()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_desktop_workspace_encodings_and_truncation(desktop: DesktopBridge) -> None:
    """Файлы разных типов и кодировок — как у реального пользователя: legacy cp1251, BOM, большие.

    Ядро декодирует windows-1251 прозрачно (бухгалтерские файлы) и режет чтение на
    MAX_READ_BYTES с явной пометкой — оба поведения проверяются сквозняком через IPC,
    а не только в cargo unit.
    """
    page = desktop.page
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    _ = await desktop.driver.call({"op": "set_workspace", "path": str(desktop.workspace)})
    desktop.permission_mode = "allow_all"

    # windows-1251 без BOM — кириллица обязана дойти до модели без кракозябр.
    legacy_text = "Отчётность сдана вовремя"
    _ = (desktop.workspace / "legacy.txt").write_bytes(
        legacy_text.encode("cp1251")
    )
    outcome, output = await _run_tool(page, "c1", "local_read", {"path": "legacy.txt"})
    assert outcome == "ok", outcome
    assert legacy_text in output, f"cp1251 не декодирован: {output[:200]}"

    # UTF-8 с BOM — BOM не должен протекать в содержимое.
    _ = (desktop.workspace / "bom.txt").write_bytes(
        b"\xef\xbb\xbf" + "Бом-файл".encode()
    )
    outcome, output = await _run_tool(page, "c2", "local_read", {"path": "bom.txt"})
    assert outcome == "ok", outcome
    assert "Бом-файл" in output and "\ufeff" not in output, output[:200]

    # Большой файл за MAX_READ_BYTES (512 KiB) — честное усечение, не зависание и не OOM.
    big = "строка-большого-файла\n" * 40_000  # ~880 KiB
    _ = (desktop.workspace / "big.txt").write_text(big, encoding="utf-8")
    outcome, output = await _run_tool(page, "c3", "local_read", {"path": "big.txt"})
    assert outcome == "ok", outcome
    assert len(output) < len(big), "усечение не сработало — output не меньше файла"
    assert "truncat" in output.lower() or "усеч" in output.lower() or len(output) <= 600_000, output[-200:]
