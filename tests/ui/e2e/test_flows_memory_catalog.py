"""Помощник кадровика. Подключаем публичный банк и проверяем ссылку после публикации.

Путь читателя — студия агента, поиск по теме, подключение, сохранение и пробный запрос.
Доказательство результата — карточка документа с адресом официальной публикации.
"""


import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_llm_payload,
    flows_open_editor,
    flows_publish_editor,
)
from tests.ui.e2e.memory_connection_helpers import inspect_memory_examples
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="connect-memory-bank",
    title="Как подключить публичный банк памяти к агенту",
    title_en="Connect a public memory bank to an agent",
    description=(
        "**Для чего:** Подключите хранилище памяти и проверьте, какие записи доступны агенту.\n\n"
        "**Какие проблемы решает:** Можно искать по теме, даже если вы не помните название банка. "
        "Диалоги с агентом не изменят справочник.\n\n"
        "**Результат:** Вы подключите банк «Трудовое право РФ» и проверите ссылку на публикацию."
    ),
    description_en=(
        "**Purpose:** Connect a memory bank and check which records the agent can use.\n\n"
        "**Problems solved:** Search by topic when you do not know a bank’s name. Conversations "
        "cannot change public material.\n\n"
        "**Result:** Connect the Russian labour law bank and verify the link it returns."
    ),
)
@pytest.mark.usefixtures("labor_law_revision")
@pytest.mark.no_test_doubles
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_flows_memory_catalog(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    await page.add_init_script("localStorage.setItem('platform:core:locale', 'ru')")
    flow_id = flows_doc_flow_id("handbook", unique_id)
    payload = flows_llm_payload(
        flow_id, name="Помощник кадровика", prompt="Отвечай кратко. Указывай источник и дату документа."
    )
    payload["nodes"]["agent"]["name"] = "Помощник кадровика"
    await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    studio = page.locator("flows-agent-focus-studio")
    tab = studio.locator(".studio-nav").get_by_text("Память", exact=True)
    await expect(tab).to_be_visible()
    await scenario.step(
        "Откройте вкладку «Память»",
        page,
        screenshot_name="memory-tab",
        focus=studio.locator(".studio-nav platform-segmented-control"),
        label_en="Open the Memory tab",
        details="В студии агента выберите «Память» рядом с «Моделью». На канве этот же раздел есть в настройках узла агента.",
        details_en="In the agent studio, select Memory next to Model. On the canvas, open the agent node settings to find the same section.",
    )

    await tab.click()
    toggle = studio.locator("[data-memory-catalog]")
    await expect(toggle).to_contain_text("Выбрать банки из каталога")
    await scenario.step(
        "Выберите готовый банк",
        page,
        screenshot_name="choose-catalog",
        focus=toggle,
        label_en="Choose an existing bank",
        details="Нажмите «Выбрать банки из каталога». Кнопка «Создать рабочую память» пригодится отдельно, если агенту нужно запоминать факты из разговоров.",
        details_en="Select Choose banks from catalog. You can also create working memory later if the agent needs to save facts from conversations.",
    )

    await toggle.click()
    catalog = studio.locator("networkle-memory-catalog")
    await catalog.get_by_text("Публичные", exact=True).click()
    await catalog.locator("input").first.fill("заработок")
    result = catalog.locator('article[data-address="publication:ru-law"]')
    await expect(result).to_contain_text("Трудовое право РФ", timeout=30_000)
    await expect(result).to_contain_text("Только чтение")
    await expect(catalog.locator("article")).to_have_count(1)
    await scenario.step(
        "Найдите справочник по теме",
        page,
        screenshot_name="search-public",
        focus=result,
        label_en="Find a reference by topic",
        details="Выберите «Публичные» и введите «заработок». Сверьте описание, издателя и выпуск. Нажмите «Подключить». Если нужного банка нет, нажмите «Показать все» и попробуйте другое слово.",
        details_en="Select Public and enter «заработок» (earnings). Check the description, publisher and edition, then select Connect. If the bank is missing, choose Show all and try another word.",
    )

    await result.locator("[data-bank-add]").click()
    await expect(result.locator("[data-bank-added]")).to_be_visible()
    await toggle.click()
    card = studio.locator("[data-memory-attached]").filter(has_text="Трудовое право РФ")
    await expect(card).to_contain_text("Только чтение")
    publish = page.locator("flows-editor-header platform-button").filter(has_text="Опубликовать")
    await expect(publish).to_be_visible()
    await scenario.step(
        "Сохраните подключение",
        page,
        screenshot_name="save-bank",
        focus=publish,
        label_en="Save the connection",
        details="Чтобы добавить ещё один банк, повторите поиск. Затем сверните каталог. Убедитесь, что в списке есть «Трудовое право РФ» с пометкой «Только чтение». Нажмите «Опубликовать».",
        details_en="Repeat the search to add more banks. Collapse the catalog and check for the read-only label on the Russian labour law bank. Select Publish.",
    )

    await flows_publish_editor(page)
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    await tab.click()
    await expect(card).to_be_visible()
    await card.locator("[data-memory-open]").click()
    editor = card.locator("flows-agent-memory-resource-editor")
    probe = editor.locator(".probe")
    await probe.locator("input").fill("средний заработок")
    await expect(probe.locator(".probe-button button")).to_be_enabled()
    await probe.scroll_into_view_if_needed()
    await scenario.step(
        "Проверьте поиск в банке",
        page,
        screenshot_name="test-query",
        focus=probe,
        label_en="Test the bank",
        details="В карточке банка откройте «Настройки и проверка». Оставьте номер выпуска пустым, чтобы каждый новый диалог начинался с последней версии. Введите «средний заработок» и нажмите «Проверить».",
        details_en="Open Settings and test on the bank card. Leave the edition blank to use the latest release at the start of each conversation. Enter «средний заработок» (average earnings) and select Check.",
    )

    await probe.locator(".probe-button").click()
    item = probe.locator(".probe-item").filter(has_text="№ 540")
    await expect(item.locator("a")).to_have_attribute(
        "href", "http://publication.pravo.gov.ru/document/0001202504250031", timeout=30_000,
    )
    await item.scroll_into_view_if_needed()
    await scenario.step(
        "Сверьте результат с первоисточником",
        page,
        screenshot_name="official-source",
        focus=item,
        label_en="Check the original publication",
        details="**Демонстрация результата.** Под запросом появилось постановление № 540. Нажмите «Открыть первоисточник» и сверьте дату и номер документа на официальном портале.\n\n**Итог.** Агент подключён к справочнику. Вы проверили поиск без отправки сообщения в чат.",
        details_en="**Result demonstration.** The result lists Resolution No. 540. Select Open source to check the date and number on the official portal.\n\n**Summary.** Your agent has access to the reference bank. You tested retrieval without sending a chat message.",
    )

    reuse = probe.locator("details.reuse")
    _, arguments = await inspect_memory_examples(reuse, "read")
    assert arguments["query"] == "средний заработок"
    assert arguments["publication_id"]
    assert "namespace" not in arguments
