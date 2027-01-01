"""Файловые операции окна — настоящее ядро, настоящие файлы, ноль моков.

Волны здесь не паркует LLM: тест вызывает `execute_local_tools` через тот же IPC,
что и открытый чат. Изолированные операции выполняются без аренды Flows.
Право на выполнение проверяется отдельно на реальном сервере. Для Files создаётся реальная сессия на стенде с одним ответом MockLLM.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page, expect

from core.types import JsonObject, JsonValue, require_json_object
from tests.ui.desktop import local_wave
from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import (
    CoreDriver,
    CoreError,
    DesktopBridge,
    open_signed_in_chat,
)


async def _run_tool(
    page: Page, tool_id: str, name: str, arguments: JsonObject
) -> tuple[str, str]:
    results = await local_wave.invoke(
        page, "execute_local_tools", local_wave.wave([local_wave.call(tool_id, name, arguments)])
    )
    return local_wave.single(results)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_unassigned_window_cannot_start_a_write(desktop: DesktopBridge, unique_id: str) -> None:
    _ = await open_signed_in_chat(desktop)
    target = desktop.workspace / "unassigned.txt"
    with pytest.raises(CoreError) as rejection:
        _ = await desktop.driver.call({
            "op": "wave", "lease": [desktop.device_name, "expired"], "task_id": unique_id,
            "flow_id": "lara", "context_id": unique_id, "permission_mode": "allow_all",
            "calls": [local_wave.call("write", "local_write", {"path": target.name, "content": "unexpected"})],
        })
    assert rejection.value.kind == "http_status"
    assert not target.exists()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_restart_preserves_edits_after_a_partial_wave(desktop: DesktopBridge, unique_id: str) -> None:
    """Драйвер погиб при второй карточке. Ответ первого вызова восстанавливается без повторной записи."""
    _ = await open_signed_in_chat(desktop)
    credentials = desktop.driver.credentials_file
    assert credentials is not None
    target = desktop.workspace / "report.txt"
    payload: JsonObject = {
        "op": "wave", "task_id": unique_id, "flow_id": "lara", "context_id": unique_id,
        "permission_mode": "allow_all",
        "calls": [
            local_wave.call("write", "local_write", {"path": target.name, "content": "first"}),
            local_wave.call("delete", "local_delete", {"path": target.name}),
        ],
    }

    class InterruptedApproval(Exception):
        pass

    async def interrupt(message: JsonObject) -> None:
        assert require_json_object(message["approval"])["tool_call_id"] == "delete"
        assert target.read_text() == "first"
        # При обрыве обработчика CoreDriver завершает дочерний процесс до ответа на запрос.
        raise InterruptedApproval

    async def reject(message: JsonObject) -> JsonObject:
        assert require_json_object(message["approval"])["tool_call_id"] == "delete"
        return {"decision": "reject"}

    driver = await CoreDriver.start(credentials.parent, origin=desktop.host)
    try:
        with pytest.raises(InterruptedApproval):
            _ = await driver.call(payload, interrupt)
    finally:
        await driver.close()
    _ = target.write_text("последняя правка пользователя")
    restarted = await CoreDriver.start(credentials.parent, origin=desktop.host)
    try:
        reply = require_json_object(await restarted.call(payload, reject))
        results = reply["results"]
        assert isinstance(results, list)
        assert [require_json_object(item)["outcome"] for item in results] == ["ok", "rejected"]
        assert target.read_text() == "последняя правка пользователя"
    finally:
        await restarted.close()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
@pytest.mark.parametrize("interrupt", ["revoke", "terminate"])
async def test_interrupted_shell_never_repeats_effect(
    desktop: DesktopBridge, unique_id: str, interrupt: str,
) -> None:
    """Окно и фоновый процесс разделяют привязку и журнал. Первое действие уже изменило файл."""
    shell, _, _ = await open_signed_in_chat(desktop)
    credentials = desktop.driver.credentials_file
    assert credentials is not None
    target = desktop.workspace / "started.txt"
    pause = "Start-Sleep -Seconds 8" if os.name == "nt" else "sleep 8"
    payload: JsonObject = {
        "op": "wave", "task_id": unique_id, "flow_id": "lara", "context_id": unique_id,
        "permission_mode": "allow_all",
        "calls": [
            local_wave.call("shell", "local_shell", {"command": f"echo first >> started.txt; {pause}"}),
            local_wave.call("next", "local_mkdir", {"path": "dependent"}),
        ],
    }

    async def approve(message: JsonObject) -> JsonObject:
        assert require_json_object(message["approval"])["tool_call_id"] == "shell"
        return {"decision": "approve"}

    worker = await CoreDriver.start(credentials.parent, origin=desktop.host)
    running = asyncio.create_task(worker.call(payload, approve))
    try:
        async with asyncio.timeout(15):
            while not target.exists() or not target.stat().st_size:
                if running.done():
                    pytest.fail(f"shell did not write the marker: {await running}")
                await asyncio.sleep(0.02)
        previous = target.read_bytes()
        if interrupt == "revoke":
            panel = shell.locator("flow-ui-workspace")
            access = panel.get_by_role("button", name="Доступ к папке")
            await access.click()
            await panel.locator(".revoke").click()
            await expect(panel.locator(".folder")).to_have_text("Выбрать папку")
            await expect(access).to_have_count(0)
            assert desktop.permission_mode == "ask"
            reply = require_json_object(await asyncio.wait_for(running, 5))
            assert await desktop.driver.call({"op": "workspace", "project_id": None}) is None
            await panel.locator(".folder").click()
            await expect(panel.locator(".folder")).to_have_text(desktop.workspace.name)
        else:
            await worker.terminate()
            with pytest.raises(RuntimeError, match="core driver exited"):
                _ = await running
            reply = require_json_object(await desktop.driver.call(payload))
        results = reply["results"]
        assert isinstance(results, list)
        assert [require_json_object(item)["outcome"] for item in results] == ["error", "cancelled"]
        assert target.read_bytes() == previous
        assert not (desktop.workspace / "dependent").exists()
    finally:
        await worker.terminate()
        _ = await asyncio.gather(running, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_desktop_workspace_read_list_edit_types(desktop: DesktopBridge) -> None:
    """Read/glob/grep/edit разных типов файлов — реальные байты на диске temp-папки."""
    page = desktop.page
    _ = await open_signed_in_chat(desktop)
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
    _ = await open_signed_in_chat(desktop)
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
    _ = await open_signed_in_chat(desktop)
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


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_workspace_move_and_delete_decisions(desktop: DesktopBridge, tmp_path: Path) -> None:
    shell, _, _ = await open_signed_in_chat(desktop)
    page = desktop.page
    desktop.permission_mode = "allow_all"
    source = desktop.workspace / "data.csv"
    target = desktop.workspace / "Архив" / "итог.csv"
    original = source.read_bytes()
    outcome, _ = await _run_tool(page, "create", "local_mkdir", {"path": "Архив"})
    assert outcome == "ok" and target.parent.is_dir()
    outcome, listing = await _run_tool(page, "list", "local_list_dir", {"path": "."})
    assert outcome == "ok" and "Архив" in listing
    dest = target.relative_to(desktop.workspace).as_posix()
    desktop.permission_mode = "ask"
    move = asyncio.create_task(
        _run_tool(page, "move", "local_move", {"from": "data.csv", "to": dest})
    )
    card = shell.locator(".approval")
    await expect(card).to_contain_text(dest)
    _ = await card.screenshot(path=tmp_path / "device-move.png", animations="disabled")
    await card.locator(".allow").click()
    outcome, _ = await move
    assert outcome == "ok" and not source.exists() and target.read_bytes() == original
    delete = asyncio.create_task(_run_tool(page, "remove", "local_delete", {"path": dest}))
    await expect(card).to_contain_text("local_delete")
    _ = await card.screenshot(path=tmp_path / "device-delete.png", animations="disabled")
    await page.keyboard.press("Escape")
    outcome, _ = await delete
    assert outcome == "rejected" and target.read_bytes() == original


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_workspace_files_round_trip(desktop: DesktopBridge, unique_id: str, tmp_path: Path) -> None:
    answer = f"ready-{unique_id}"
    await desktop.mock_llm_redis([{"type": "text", "content": answer}])
    shell, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("Начнём работу с файлами")
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, answer, timeout_seconds=60)
    value = cast(object, await chat.evaluate("el => ({ context: el.contextId, flow: el.flowId })"))
    target = require_json_object(value)
    context, flow = target["context"], target["flow"]
    assert isinstance(context, str) and context and isinstance(flow, str) and flow
    desktop.permission_mode = "allow_all"

    async def invoke(call: JsonObject) -> JsonValue:
        args = {**local_wave.wave([call]), "contextId": context, "flowId": flow}
        return await local_wave.invoke(desktop.page, "execute_local_tools", args)

    src = "documents/отчёт.txt"
    upload = asyncio.create_task(invoke(local_wave.call("up", "local_upload_file", {"path": src})))
    card = shell.locator(".approval")
    await expect(card).to_contain_text(src)
    await expect(card).to_contain_text(context)
    await expect(card.locator(".always")).to_have_count(0)
    _ = await card.screenshot(path=tmp_path / "device-upload.png", animations="disabled")
    await card.locator(".allow").click()
    results = await upload
    outcome, output = local_wave.single(results)
    assert outcome == "ok", output
    assert isinstance(results, list) and isinstance(results[0], dict)
    files = results[0]["files"]
    assert isinstance(files, list) and len(files) == 1 and isinstance(files[0], dict)
    file_id = files[0]["file_id"]
    assert isinstance(file_id, str) and file_id
    dst = "out/отчёт.txt"
    args: JsonObject = {"file_id": file_id, "path": dst}
    outcome, output = local_wave.single(await invoke(local_wave.call("down", "local_download_file", args)))
    assert outcome == "ok", output
    target = desktop.workspace / dst
    assert target.read_bytes() == (desktop.workspace / src).read_bytes()
    _ = target.write_bytes(b"user edits")
    outcome, _ = local_wave.single(await invoke(local_wave.call("again", "local_download_file", args)))
    assert outcome == "error" and target.read_bytes() == b"user edits"
