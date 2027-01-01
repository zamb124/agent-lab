"""Lara conversations through the real companion core in a disposable workspace."""

from pathlib import Path

import pytest
from playwright.async_api import expect

from core.i18n import t
from core.models.i18n_models import Language
from core.types import JsonObject
from tests.flows.agent_skills_harness import text_response, tool_call, tool_receipts
from tests.sandbox.evidence import observe
from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import WORKSPACE_SKILL, DesktopBridge, open_signed_in_chat
from tests.ui.e2e.flows_e2e_helpers import flows_reveal_activity
from tests.ui.e2e_worker import ui_e2e_company_id

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(340)]


async def test_lara_local_files(desktop: DesktopBridge, tmp_path: Path, request: pytest.FixtureRequest) -> None:
    shell, chat, composer = await open_signed_in_chat(desktop)
    await expect(chat).to_have_attribute("flow-id", "lara")
    root = desktop.workspace
    article = chat.locator("article.task").last
    card = shell.locator(".approval .card")

    async def turn(
        prompt: str, answer: str, *, decisions: tuple[tuple[str, bool], ...] = (), **commands: JsonObject,
    ) -> dict[str, str]:
        desktop.permission_mode = "ask" if decisions else "allow_all"
        await desktop.mock_llm_redis([
            WORKSPACE_SKILL, *(tool_call(name, **args) for name, args in commands.items()), text_response(answer),
        ])
        previous = await article.get_attribute("data-task-id") if await article.count() else None
        await composer.fill(prompt)
        await composer.press("Enter")
        denied = {name for name, allow in decisions if not allow}
        for name, allow in decisions:
            await expect(card).to_contain_text(name, timeout=40_000)
            if name in {"local_delete", "local_upload_file"}:
                await expect(card.locator(".always")).to_have_count(0)
            if name == "local_shell":
                await expect(card.locator("pre")).to_have_text(str(commands[name]["command"]))
                await expect(card.locator(".tool")).to_be_visible()
            choice = "allow" if allow else "deny"
            _ = await card.screenshot(path=tmp_path / f"device-{name}-{choice}.png", animations="disabled")
            await card.locator(f"button.{choice}").click()
        if previous:
            await expect(article).not_to_have_attribute("data-task-id", previous, timeout=30_000)
        await expect(article.locator(".bubble.assistant").last).to_contain_text(answer, timeout=60_000)
        await assert_turn_completes(desktop.page, chat, answer, timeout_seconds=60)
        chips = article.locator('.fu-chip[data-kind="local_tool"]')
        await flows_reveal_activity(chips.first, timeout=15_000)
        await expect(chips).to_have_count(len(commands))
        task_id = await article.get_attribute("data-task-id")
        assert task_id
        values: dict[str, str] = {}
        receipts = await tool_receipts(ui_e2e_company_id(), task_id)
        for receipt in receipts.values():
            tool = receipt.name
            if tool == "load_agent_skill":
                assert receipt.status == "ok"
                continue
            assert receipt.status == ("rejected" if tool in denied else "ok"), tool
            values[tool] = str(receipt.result)
        assert list(values) == list(commands)
        stem = f"device-chat-{next(iter(commands))}" + ("-denied" if denied else "")
        for index, name in enumerate(commands):
            chip = chips.nth(index)
            await expect(chip).to_contain_text(t(f"flow_ui.tool_title_{name}", Language.RU))
            await expect(chip).to_have_attribute("data-status", "rejected" if name in denied else "done")
            await expect(chip).to_be_in_viewport()
            observe(request, "companion", name, stem)
        _ = await chat.screenshot(path=tmp_path / f"{stem}.png", animations="disabled")
        return values

    async def decline(name: str, prompt: str, args: JsonObject) -> None:
        rejected = await turn(prompt, "Действие отклонено.", decisions=((name, False),), **{name: args})
        if name == "local_upload_file":
            assert "file_id " not in rejected[name]

    original = "documents/отчёт.txt"
    data = await turn(
        "Найди отчёт и заметки, проверь продажи.", "В отчёте рост на 12%. Нашла заметку.",
        local_list_dir={"path": "."}, local_glob={"pattern": "**/*"},
        local_grep={"pattern": "поставщику", "path": "documents"}, local_read={"path": original},
    )
    assert "documents" in data["local_list_dir"] and original in data["local_glob"]
    assert "notes.md" in data["local_grep"] and "12%" in data["local_read"]
    command: JsonObject = {"command": "cat data.csv > stock-copy.csv", "timeout_seconds": 10}
    await decline("local_shell", "Сделай копию остатков командой.", command)
    assert not (root / "stock-copy.csv").exists()
    stock = await turn(
        "Скопируй остатки командой и прочитай копию.", "На складе 10 штук A-1.",
        decisions=(("local_shell", True),), local_shell=command, local_read={"path": "stock-copy.csv"},
    )
    assert "A-1;10" in stock["local_read"]
    assert (root / "stock-copy.csv").read_bytes() == (root / "data.csv").read_bytes()
    source, target = "сводка.txt", "Архив/итог.txt"
    write: JsonObject = {"path": source, "content": "Рост 10%"}
    mkdir: JsonObject = {"path": "Архив"}
    await decline("local_write", "Создай сводку.", write)
    await decline("local_mkdir", "Создай папку архива.", mkdir)
    assert not (root / source).exists() and not (root / "Архив").exists()
    _ = await turn(
        "Создай сводку и папку архива.", "Сводка и папка готовы.",
        decisions=(("local_write", True), ("local_mkdir", True)),
        local_write=write, local_mkdir=mkdir,
    )
    assert (root / source).read_text() == "Рост 10%" and (root / "Архив").is_dir()
    edit: JsonObject = {"path": source, "search_text": "10%", "replacement_text": "12%"}
    move: JsonObject = {"from": source, "to": target}
    await decline("local_edit", "Исправь рост в сводке.", edit)
    await decline("local_move", "Перенеси сводку в архив.", move)
    assert (root / source).read_text() == "Рост 10%" and not (root / target).exists()
    _ = await turn(
        "Исправь рост на 12% и перенеси сводку в архив.", "Исправила процент и перенесла сводку.",
        decisions=(("local_edit", True), ("local_move", True)),
        local_edit=edit, local_move=move,
    )
    assert not (root / source).exists() and (root / target).read_text() == "Рост 12%"
    await decline("local_upload_file", "Прикрепи сводку.", {"path": target})
    upload = await turn(
        "Прикрепи сводку к диалогу.", "Сводка загружена в этот диалог.",
        decisions=(("local_upload_file", True),), local_upload_file={"path": target},
    )
    key = upload["local_upload_file"].partition("file_id ")[2]
    assert key
    copy = "резерв.txt"
    await decline("local_download_file", "Скачай резервную копию.", {"file_id": key, "path": copy})
    assert not (root / copy).exists()
    _ = await turn(
        "Скачай резервную копию.", "Резервная копия сохранена.", decisions=(("local_download_file", True),),
        local_download_file={"file_id": key, "path": copy},
    )
    assert (root / copy).read_bytes() == (root / target).read_bytes()
    for allow in (False, True):
        _ = await turn(
            "Удали резервную копию." if not allow else "Запроси удаление копии ещё раз.",
            "Копия удалена." if allow else "Удаление отменено.",
            decisions=(("local_delete", allow),), local_delete={"path": copy},
        )
        assert (root / copy).exists() is not allow
        assert (root / target).read_text() == "Рост 12%"
