"""Подключение банка компании, правка записи и проверка поиска в студии агента."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.crm_activity_tasks_helpers import (
    crm_api_create_entity,
    crm_api_create_relationship,
    crm_api_ensure_namespace,
)
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_llm_payload,
    flows_open_editor,
    flows_publish_editor,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder



async def _seed_memory_chain(origin: str, auth_token: str, *, namespace: str) -> None:
    first = await crm_api_create_entity(
        origin, auth_token, namespace=namespace, entity_type="observation",
        name="Первое впечатление о темпе Ивана",
        description="Иван казался спокойным к срокам — впечатление первой недели.",
        attributes={"kind": "world"},
    )
    correction = await crm_api_create_entity(
        origin, auth_token, namespace=namespace, entity_type="observation",
        name="Уточнение: Иван жёстко держит дедлайны",
        description="Новое наблюдение вытесняет первое: Иван всегда привязывает работу к жёстким датам.",
        attributes={"kind": "world"},
    )
    await crm_api_create_relationship(
        origin, auth_token, namespace=namespace, source_entity_id=correction,
        target_entity_id=first, relationship_type="supersedes",
    )


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="agent-memory-transition",
    title="Как подключить банк компании и проверить его записи",
    title_en="Connect a company bank and inspect its records",
    description=(
        "**Для чего:** Дать агенту доступ к договорённостям с клиентом и проверить срок сдачи отчёта.\n\n"
        "**Какие проблемы решает:** Нужно использовать записи коллег и при этом управлять сохранением новых фактов из чата.\n\n"
        "**Результат:** Вы подключите существующий банк, уточните одну запись и проверите, что найдёт агент."
    ),
    description_en=(
        "**Purpose:** Help an agent look up an agreement with a customer about a reporting deadline.\n\n"
        "**Problems solved:** Use records your colleagues already maintain and control whether conversations add new facts.\n\n"
        "**Result:** Connect an existing bank, update a record and check what the agent can retrieve."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240, func_only=True)
async def test_flows_agent_memory_transition(
    flows_ui: AppUI,
    crm_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("memory_transition", unique_id)
    bank = f"reports-{unique_id[:5]}"
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(flow_id, name="Помощник Зелёного сада", prompt="Отвечай кратко."),
    )
    # Существующий банк компании — его имя появится в подсказках поля.
    await crm_api_ensure_namespace(crm_ui.origin, auth_token_system, namespace=bank, template_id="agent_memory")
    # Реальный факт в банке — recall-отладчик доказывается живой находкой с каналами.
    await crm_api_create_entity(
        crm_ui.origin,
        auth_token_system,
        entity_type="fact",
        attributes={"kind": "world"},
        namespace=bank,
        name="Срок отчёта для Ивана",
        description="Иван сказал, что отчёт нужен строго до полудня пятницы, иначе он не успеет к планёрке.",
    )
    # Пара наблюдений с вытеснением — мини-граф памяти показывает живую supersedes-связь.
    await _seed_memory_chain(crm_ui.origin, auth_token_system, namespace=bank)

    await page.add_init_script("localStorage.setItem('platform:core:locale', 'ru')")
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    studio = page.locator("flows-agent-focus-studio")
    await studio.locator(".studio-nav").get_by_text("Память", exact=True).click()
    toggle = studio.locator("[data-memory-catalog]")
    await toggle.click()
    catalog = studio.locator("flows-memory-catalog")
    await catalog.get_by_role("button", name="Компания", exact=True).click()
    await catalog.locator("input").first.fill(bank)
    result = catalog.locator(f'article[data-address="{bank}"]')
    await expect(result).to_be_visible(timeout=30_000)
    await scenario.step(
        "Найдите банк компании",
        page,
        screenshot_name="company-results",
        focus=result,
        label_en="Find your company bank",
        details="В студии агента откройте «Память» → «Выбрать банки из каталога» → «Компания». Начните вводить название банка. В нашем примере клиентские договорённости хранятся в банке reports. Нажмите «Подключить».",
        details_en="In the studio, select Memory → Choose banks from catalog → Company. Start typing the bank’s name. In this example, the reports bank holds client agreements. Select Connect.",
    )

    await result.locator("[data-bank-add]").click()
    await expect(result.locator("[data-bank-added]")).to_be_visible()
    await toggle.click()
    card = studio.locator("[data-memory-attached]").filter(has_text=bank)
    await expect(card).to_contain_text("Без автозаписи")
    await scenario.step(
        "Проверьте режим записи",
        page,
        screenshot_name="company-bank",
        focus=card,
        label_en="Check how the bank is used",
        details="Сверните каталог. «Без автозаписи» означает, что агент может искать в банке, а новые факты из переписки туда автоматически не попадут. Нажмите «Настройки и проверка».",
        details_en="Collapse the catalog. With automatic capture off, the agent can search this bank without adding new facts from chats. Select Settings and test.",
    )

    await card.locator("[data-memory-open]").click()
    memory_editor = card.locator("flows-agent-memory-resource-editor")
    fact = memory_editor.locator(".memory-item").filter(has_text="Срок отчёта для Ивана")
    await expect(fact).to_be_visible(timeout=20_000)
    await expect(memory_editor.locator("a.open-memory")).to_have_attribute("href", "/crm/notes")
    await fact.evaluate("el => el.scrollIntoView({block:'center'})")
    await scenario.step(
        "Найдите договорённость в ленте",
        page,
        screenshot_name="memory-feed-in-node",
        focus=fact,
        label_en="Find the agreement in the feed",
        details="Прокрутите до последних записей. Здесь видно, что Иван ждёт отчёт до полудня пятницы. Если у вас есть права на изменение банка, нажмите на заголовок записи.",
        details_en="Scroll to the recent entries. Ivan expects his report by noon on Friday. If you can edit the bank, select the record title.",
    )

    await fact.locator(".memory-item-head").click()
    name_field = memory_editor.locator(".memory-edit-name input")
    deadline_title = "Срок отчёта для Ивана — пятница до полудня"
    await name_field.fill(deadline_title)
    save = memory_editor.locator(".memory-save")
    await expect(save).to_be_visible()
    await scenario.step(
        "Уточните заголовок",
        page,
        screenshot_name="edit-record",
        focus=save,
        label_en="Clarify the title",
        details="Вынесите срок в заголовок и нажмите «Сохранить». Изменение увидят все, кто пользуется этим банком. В банке с пометкой «Только чтение» правки недоступны.",
        details_en="Include the deadline in the title and select Save. Everyone using this bank will see the update. You cannot edit records in a read-only bank.",
    )

    await save.click()
    await expect(memory_editor.locator(".memory-item-name").filter(has_text=deadline_title)).to_be_visible(timeout=15_000)
    graph = memory_editor.locator("crm-mini-graph")
    await expect(graph).to_be_visible(timeout=15_000)
    await expect(page.get_by_text("Сущность обновлена", exact=True)).to_be_hidden(timeout=12_000)
    await graph.evaluate("el => el.scrollIntoView({block:'center'})")
    await scenario.step(
        "Посмотрите связи между записями",
        page,
        screenshot_name="memory-graph-in-node",
        focus=graph,
        label_en="Explore related records",
        details="Ниже ленты расположен граф. В этом примере два наблюдения связаны между собой. Так можно проследить, как менялись сведения о клиенте.",
        details_en="The graph below the feed shows two related observations. Follow the connection to see how the team’s understanding of the customer changed.",
    )

    probe = memory_editor.locator(".probe")
    await probe.locator("input").fill("Срок отчёта для Ивана")
    await probe.locator(".probe-button").click()
    match = probe.locator(".probe-item").filter(has_text=deadline_title)
    await expect(match).to_be_visible(timeout=20_000)
    await match.evaluate("el => el.scrollIntoView({block:'center'})")
    await scenario.step(
        "Проверьте поиск и опубликуйте агента",
        page,
        screenshot_name="memory-probe-recall",
        focus=match,
        label_en="Test the search and publish the agent",
        details="**Демонстрация результата.** Введите «Срок отчёта для Ивана» в поле проверки и нажмите «Проверить». В результате виден новый заголовок. Нажмите «Опубликовать» вверху страницы, чтобы сохранить подключение.\n\n**Итог.** Агент находит уточнённый срок в банке компании. Автозапись диалогов выключена.",
        details_en="**Result demonstration.** Enter ‘Ivan’s reporting deadline’ in the test field and select Check. The new title appears in the results. Select Publish at the top of the editor to save the connection.\n\n**Summary.** The agent finds the updated deadline in the company bank. Automatic capture remains off.",
    )
    await flows_publish_editor(page)
