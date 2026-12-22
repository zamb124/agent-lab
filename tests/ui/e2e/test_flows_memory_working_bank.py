"""Владелец создаёт рабочий банк, публикует агента и закрывает банк для записи.

Проверяем, что банк появился в каталоге и после перезагрузки доступен только для чтения.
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
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="working-memory-bank",
    title="Как создать рабочую память и запретить запись в банк",
    title_en="Create working memory and lock the bank",
    description=(
        "**Для чего:** Настройте, что агент запоминает во время разговора и какие сведения сохранять "
        "нельзя.\n\n"
        "**Какие проблемы решает:** Отключение автозаписи у одного агента не защищает банк от правок "
        "других пользователей и агентов.\n\n"
        "**Результат:** Вы создадите банк и включите режим «Только чтение» для всей компании. Для "
        "этого нужны права управления банками."
    ),
    description_en=(
        "**Purpose:** Define what the agent remembers during a conversation and which details to "
        "exclude.\n\n"
        "**Problems solved:** Disabling automatic capture for one agent still allows other agents and "
        "users to edit the bank.\n\n"
        "**Result:** Create a bank and set it to read-only for the whole company. You need permission "
        "to manage banks."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_flows_memory_working_bank(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    await page.add_init_script("localStorage.setItem('platform:core:locale', 'ru')")
    flow_id = flows_doc_flow_id("orders", unique_id)
    payload = flows_llm_payload(flow_id, name="Помощник по заказам", prompt="Уточняй сроки доставки.")
    payload["nodes"]["agent"]["name"] = "Заказы"
    await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    studio = page.locator("flows-agent-focus-studio")
    tab = studio.locator(".studio-nav").get_by_text("Память", exact=True)
    await tab.click()
    create = studio.locator("[data-memory-attach]")
    await expect(create).to_be_visible()
    await scenario.step(
        "Создайте рабочую память",
        page,
        screenshot_name="create-bank",
        focus=create,
        label_en="Create working memory",
        details="Откройте «Память» в студии агента. Нажмите «Создать рабочую память». Если кнопки нет, проверьте, куда агент уже сохраняет факты. Автозапись можно включить только для одного банка.",
        details_en="Open Memory in the studio and select Create working memory. If the option is missing, check where the agent already saves facts. Only one bank can receive automatic updates.",
    )

    await create.click()
    card = studio.locator("[data-memory-attached]")
    await expect(card).to_contain_text("Автозапись включена", timeout=30_000)
    address = (await card.locator(".memory-card-namespace").inner_text()).strip()
    assert address.startswith("zakazy-memory")
    await expect(page.get_by_text("Рабочая память добавлена", exact=False)).to_be_hidden(timeout=15_000)
    await scenario.step(
        "Запомните имя банка",
        page,
        screenshot_name="new-bank",
        focus=card,
        label_en="Note the bank name",
        details="Агент предложит имя на основе своего названия. Проверьте его и нажмите «Опубликовать». После публикации агент сможет сохранять факты из диалогов.",
        details_en="The suggested bank name comes from the agent name. Check it and select Publish. The agent can then save facts from conversations.",
    )

    await flows_publish_editor(page)
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    await tab.click()
    await studio.locator("[data-memory-catalog]").click()
    catalog = studio.locator("networkle-memory-catalog")
    await catalog.get_by_role("button", name="Компания", exact=True).click()
    await catalog.locator("input").first.fill(address)
    result = catalog.locator(f'article[data-address="{address}"]')
    lock = result.get_by_text("Запретить запись", exact=True)
    await expect(lock).to_be_visible(timeout=30_000)
    await result.scroll_into_view_if_needed()
    await scenario.step(
        "Найдите банк в каталоге",
        page,
        screenshot_name="lock-bank",
        focus=result,
        label_en="Find the bank in the catalog",
        details="Когда захотите остановить изменения, откройте каталог, выберите «Компания» и введите имя банка. Проверьте пометку «Подключён». Нажмите «Запретить запись».",
        details_en="When you want to stop changes, open the catalog, select Company and search by name. Check the Connected label, then select Lock bank.",
    )

    await lock.click()
    confirm = result.get_by_text("Подтвердить", exact=True)
    await expect(confirm).to_be_visible()
    await expect(result).to_contain_text("всех агентов")
    await result.scroll_into_view_if_needed()
    await scenario.step(
        "Проверьте, кого затронет запрет",
        page,
        screenshot_name="confirm-lock",
        focus=result,
        label_en="Check who will be affected",
        details="Запрет сразу коснётся всех агентов и редакторов компании. Если нужно остановить запись только для этого агента, нажмите «Отмена» и выключите автозапись в его настройках памяти.",
        details_en="The change affects all agents and editors in the company. To stop updates from this agent alone, select Cancel and turn off automatic capture in the agent’s memory settings.",
    )

    await confirm.click()
    await expect(result).to_contain_text("Только чтение", timeout=30_000)
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    await tab.click()
    await expect(card).to_contain_text("Только чтение", timeout=30_000)
    await scenario.step(
        "Убедитесь, что банк защищён",
        page,
        screenshot_name="locked",
        focus=card,
        label_en="Verify the read-only status",
        details="**Демонстрация результата.** Нажмите «Подтвердить». Откройте вкладку «Память» заново. В карточке банка появилась пометка «Только чтение».\n\n**Итог.** Записи доступны для поиска. Чтобы возобновить изменения, выберите «Разрешить запись» в каталоге. У агентов с включённой автозаписью она снова заработает.",
        details_en="**Result demonstration.** Confirm and reopen Memory. The bank now shows a read-only label.\n\n**Summary.** Existing records remain searchable. To resume updates, allow writing in the catalog. Agents with automatic capture enabled will start saving facts again.",
    )
