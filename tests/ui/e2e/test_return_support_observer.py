"""Локальный протокол первой пробы. Записи проверки хранятся только в tmp_path."""

import json
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from core.types import parse_json_object, require_json_array, require_json_object

FORM = Path(__file__).resolve().parents[3] / (
    "docs/research/linnex-benchmark-2026-12/roadmap/evidence/iteration-01/usability.html"
)


@pytest.mark.asyncio
async def test_observer_resume(page: Page, tmp_path: Path) -> None:
    _ = await page.goto(FORM.as_uri())
    score = page.locator("#score")
    restore = page.locator("input[type=file]")
    save = page.get_by_role("button", name="Скачать записи в JSON")
    await expect(score).to_contain_text("Заполнено 0/5")
    await expect(restore).to_be_attached()
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await page.get_by_role("button", name="Начать отсчёт").click()
    await expect(save).to_be_disabled()
    await expect(restore).to_be_disabled()
    await page.get_by_role("button", name="Остановить").click()
    group = page.get_by_role("group")
    assert float(await group.get_by_label("Время, с").input_value()) > 0
    file = tmp_path / "progress.json"
    for index in range(1, 6):
        await page.get_by_role("button", name=f"Участник {index}").click()
        await group.get_by_label("Устройство").fill("Техническая проверка")
        await group.get_by_label("Действий").fill("2")
        await group.get_by_label("Время, с").fill("30.001" if index == 1 else "30")
        await group.get_by_label("Что это значит").fill("Выплату надо проверить отдельно")
        for name in ("found", "help", "understood", "recipient", "cancel"):
            _ = await group.locator(f"select[name={name}]").select_option("Нет" if name == "help" else "Да")
        await expect(score).to_contain_text(f"Заполнено {index}/5")
        if index == 1:
            async with page.expect_download() as download:
                await save.click()
            await (await download.value).save_as(file)
            data = parse_json_object(file.read_bytes())
            assert data["completed"] == 1 and data["fast"] == 0
            data["completed"] = 5
            data["fast"] = 5
            _ = file.write_text(json.dumps(data), encoding="utf-8")
            _ = await page.goto("about:blank")
            _ = await page.goto(FORM.as_uri())
            async with page.expect_file_chooser() as choice:
                await page.get_by_role("button", name="Продолжить из файла").press("Enter")
            await (await choice.value).set_files(file)
            await expect(score).to_contain_text("Заполнено 1/5 · В срок без помощи 0/5")
            await expect(group).to_have_accessible_name("Участник 2")
    await expect(score).to_contain_text("Цели по пониманию достигнуты")
    await expect(score).to_contain_text("В срок без помощи 4/5 · Поняли 5/5")
    _ = await group.get_by_label("Понадобилась подсказка").select_option("Да")
    await expect(score).to_contain_text("Требуются изменения")
    _ = await group.get_by_label("Понадобилась подсказка").select_option("Нет")
    _ = await group.get_by_label("Самостоятельно").select_option("Нет")
    await expect(score).to_contain_text("Требуются изменения")
    await expect(restore).to_be_disabled()
    _ = await page.goto("about:blank")
    _ = await page.goto(FORM.as_uri())
    data = parse_json_object(file.read_bytes())
    rows = require_json_array(data["records"])
    last = require_json_object(rows[-1])
    last["participant"] = 1
    rows[-1] = last
    data["records"] = rows
    _ = file.write_text(json.dumps(data), encoding="utf-8")
    await restore.set_input_files(file)
    await expect(page.get_by_role("alert")).to_contain_text("Проверьте файл")
    await expect(score).to_contain_text("Заполнено 0/5")
    await expect(group.get_by_label("Время, с")).to_be_empty()
    _ = file.write_text("{}", encoding="utf-8")
    await restore.set_input_files(file)
    await expect(page.get_by_role("alert")).to_contain_text("Ожидаются пять записей")
    _ = file.write_text("{", encoding="utf-8")
    await restore.set_input_files(file)
    await expect(page.get_by_role("alert")).to_contain_text("Нужна выгрузка JSON")
