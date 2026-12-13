"""UI E2E сценарии Flows: первые шаги (главная и создание первого агента).

Сквозной пример «Зелёный сад» — см. docs/scenarios/flows/CATALOG.md.
"""

from __future__ import annotations

import os
import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.flows_e2e_helpers import (
    GREEN_GARDEN_AGENT_NAME,
    flows_api_create_flow,
    flows_chat_echo_payload,
    flows_chat_send_message,
    flows_click_platform_button,
    flows_doc_flow_id,
    flows_e2e_open_lara_chat,
    flows_expect_agent_editor,
    flows_fill_identity,
    flows_seed_mock_llm,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

os.environ.setdefault("UI_E2E_USE_LVH_ME", "1")


@pytest.mark.scenario(
    service="flows",
    tag="getting-started",
    doc_slug="flows-home-tour",
    title="Знакомство с Flows: главная и каталог агентов",
    description=(
        "**Для чего:** эта инструкция поможет освоиться на главной странице Flows "
        "и научиться находить нужного агента и открывать с ним чат.\n\n"
        "**Какие проблемы решает:** новый пользователь часто не понимает, где список "
        "агентов, как открыть диалог или редактор и куда нажимать в первую очередь.\n\n"
        "**Результат:** вы найдёте «Помощника Зелёного сада» в каталоге и откроете с ним "
        "рабочий чат."
    ),
    title_en="Getting to know Flows: home and agent catalog",
    description_en=(
        "**What for:** this guide helps you get comfortable on the Flows home page "
        "and learn how to find an agent and open a chat with it.\n\n"
        "**Problems it solves:** new users often can't tell where the agent list is, "
        "how to open a dialog or the editor, and what to click first.\n\n"
        "**Result:** you will find the Green Garden Assistant in the catalog and open a "
        "working chat with it."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_flows_home_tour(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    secrets_service,
    taskiq_worker,
) -> None:
    _ = secrets_service, taskiq_worker
    flow_id = flows_doc_flow_id("home_tour", unique_id)
    payload = flows_chat_echo_payload(flow_id, name=GREEN_GARDEN_AGENT_NAME)
    await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)

    page = ui_page_system
    await page.goto(f"{flows_ui.origin}/flows/", wait_until="domcontentloaded")
    await expect(page.locator("flows-app")).to_be_visible(timeout=30_000)
    await expect(page.locator("flows-home-page")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте главную Flows",
        page,
        screenshot_name="flows-home-opened",
        label_en="Open the Flows home page",
        details=(
            "Откройте Flows. В центре — ваши агенты и кнопка создания. "
            "Слева можно искать агента по имени. Рядом с созданием агента — сессии и задачи оператора."
        ),
        details_en=(
            "Open Flows to see your agents and the create button. Search by name on "
            "the left. Sessions and operator tasks are next to the create button."
        ),
        focus=page.locator("flows-home-page .catalog-actions"),
    )

    catalog_actions = page.locator("flows-home-page .catalog-actions").first
    await expect(catalog_actions).to_be_visible(timeout=15_000)
    operator_button = (
        catalog_actions.locator("platform-button")
        .filter(has_text=re.compile(r"Оператор|Operator|HITL"))
        .first
    )
    await expect(operator_button).to_be_visible(timeout=15_000)
    sessions_button = (
        catalog_actions.locator("platform-button")
        .filter(has_text=re.compile(r"Сессии|Sessions"))
        .first
    )
    await sessions_button.locator("button").first.click()
    sessions_modal = page.locator("flows-sessions-modal").first
    await expect(sessions_modal).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте недавние сессии",
        page,
        screenshot_name="recent-sessions-modal",
        label_en="Open recent sessions",
        details=(
            "Кнопка «Сессии» открывает список недавних диалогов с агентами. Здесь можно "
            "продолжить разговор или посмотреть, какие агенты недавно запускались."
        ),
        details_en=(
            "Sessions opens recent agent conversations. Use the list to resume a dialog "
            "or see which agents ran recently."
        ),
        focus=sessions_modal,
    )
    await page.keyboard.press("Escape")
    await expect(sessions_modal).to_be_hidden(timeout=15_000)

    connect_grid = page.locator("flows-home-page .connect-grid").first
    await expect(connect_grid).to_be_visible(timeout=15_000)
    skills_card = connect_grid.locator(".connect-card").filter(has_text=re.compile(r"Skills")).first
    await expect(skills_card).to_be_visible(timeout=15_000)
    await skills_card.scroll_into_view_if_needed()
    await scenario.step(
        "Посмотрите карточку Skills и помощника платформы",
        page,
        screenshot_name="home-skills-and-assistant",
        label_en="Review the Skills card and platform assistant",
        details=(
            "Ниже на главной есть блок подключений: среди карточек — Skills (библиотека "
            "процедур для агентов). Отсюда можно перейти в каталог Skills. Встроенный "
            "помощник Lara открывается из чата или отдельной инструкции «Чат с Lara»."
        ),
        details_en=(
            "In the connections block, Skills opens the agents' procedure library. "
            "The built-in Lara assistant is available from chat."
        ),
        focus=skills_card,
    )

    catalog = page.locator("flows-catalog-list").first
    await expect(catalog).to_be_visible(timeout=30_000)
    search = catalog.locator("platform-modal-search-field").first
    await search.locator("input").fill(GREEN_GARDEN_AGENT_NAME)
    card = (
        catalog.locator("flow-card")
        .filter(has_text=flow_id)
        .filter(has_text=GREEN_GARDEN_AGENT_NAME)
    )
    await expect(card).to_be_visible(timeout=30_000)
    await card.scroll_into_view_if_needed()
    await scenario.step(
        "Найдите нужного агента в каталоге",
        page,
        screenshot_name="agent-found-in-catalog",
        label_en="Find the agent in the catalog",
        details=(
            "Введите часть названия в поиск каталога. Список сузится до подходящих "
            "агентов — так удобно находить нужного помощника, когда их много. "
            "Появится карточка «Помощника Зелёного сада»."
        ),
        details_en=(
            "Type part of the name into catalog search. The narrowed list shows the "
            "Green Garden Assistant card."
        ),
        focus=card,
    )

    toggle = card.locator("[data-action='toggle-branches'] button")
    await toggle.click()
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    editor_button = card.locator("[data-action='edit-flow']").first
    chat_button = card.locator("[data-action='open-chat']").first
    await expect(editor_button).to_be_visible(timeout=15_000)
    await expect(chat_button).to_be_visible(timeout=15_000)
    await scenario.step(
        "Раскройте карточку агента",
        page,
        screenshot_name="agent-card-actions",
        label_en="Reveal agent card actions",
        details=(
            "Нажмите стрелку справа от имени, чтобы увидеть ветки агента. "
            "Карандаш открывает редактор, а имя агента — чат."
        ),
        details_en=(
            "Use the arrow to see the agent’s branches. The pencil opens the editor "
            "and the agent’s name opens chat."
        ),
        focus=chat_button,
    )
    await chat_button.locator("button").click()
    await expect(page.locator("flows-chat-page platform-flow-ui")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте чат агента",
        page,
        screenshot_name="agent-chat-opened",
        label_en="Open the agent chat",
        details=(
            "Нажмите имя агента в карточке. Откроется диалог, в котором можно "
            "общаться с помощником как обычный покупатель. Это главный способ проверить "
            "агента в деле."
        ),
        details_en=(
            "Click the agent’s name on the card. The dialog lets you test the assistant as a customer."
        ),
        focus=page.locator("flows-chat-page platform-flow-ui"),
    )

    await flows_chat_send_message(page, "Здравствуйте! Подскажите про доставку.")
    reply = page.get_by_text(re.compile(r"chat-ok:"), exact=False).first
    await expect(reply).to_be_visible(timeout=120_000)
    await scenario.step(
        "Проверьте ответ агента",
        page,
        screenshot_name="agent-answered",
        label_en="Check the agent reply",
        details=(
            "**Демонстрация результата.** Отправьте вопрос и дождитесь ответа в ленте "
            "чата — видимый ответ подтверждает, что агент найден и работает.\n\n"
            "**Итог.** Теперь вы умеете ориентироваться на главной Flows, находить "
            "быстрые действия и сессии, находить агента в каталоге и открывать с ним "
            "рабочий чат."
        ),
        details_en=(
            "**Result demonstration.** Send a question and wait for the reply in the chat "
            "feed; a visible answer confirms the agent is found and working.\n\n"
            "**Summary.** You can now navigate the Flows home, use quick actions and "
            "sessions, find an agent in the catalog, and open a working chat with it."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="flows",
    tag="getting-started",
    doc_slug="create-first-agent",
    title="Создаём первого агента из шаблона",
    description=(
        "**Для чего:** эта инструкция поможет создать собственного агента, не собирая "
        "граф с нуля.\n\n"
        "**Какие проблемы решает:** новичку непонятно, с какого шаблона начать и какие "
        "поля нужно заполнить при создании.\n\n"
        "**Результат:** «Помощник Зелёного сада» создан и открыт в редакторе с готовыми "
        "нодами."
    ),
    title_en="Create your first agent from a template",
    description_en=(
        "**What for:** this guide helps you create your own agent without building a "
        "graph from scratch.\n\n"
        "**Problems it solves:** beginners aren't sure which template to start from and "
        "which fields to fill in when creating an agent.\n\n"
        "**Result:** the Green Garden Assistant is created and opened in the editor with "
        "ready-made nodes."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_flows_create_first_agent(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    page = ui_page_system
    await page.goto(f"{flows_ui.origin}/flows/", wait_until="domcontentloaded")
    await expect(page.locator("flows-home-page")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте каталог агентов",
        page,
        screenshot_name="catalog-before-create",
        label_en="Open the agent catalog",
        details=(
            "На главной Flows слева находится каталог агентов. Здесь можно не только "
            "искать готовых помощников, но и создать нового."
        ),
        details_en=(
            "On the Flows home, the agent catalog is on the left. Here you can not only "
            "search existing assistants but also create a new one."
        ),
        focus=page.locator("flows-home-page .catalog-actions"),
    )

    create_button = page.locator("flows-catalog-list [data-action='create-flow']").first
    await expect(create_button).to_be_visible(timeout=30_000)
    await create_button.click()
    modal = page.locator("flows-flow-create-modal").first
    await expect(modal).to_be_visible(timeout=30_000)
    await scenario.step(
        "Выберите шаблон агента",
        page,
        screenshot_name="create-wizard-templates",
        label_en="Choose an agent template",
        details=(
            "Выберите «Помощник в чате». В редакторе вы сможете указать, "
            "как отвечать покупателям и какие инструменты использовать."
        ),
        details_en=(
            "Select Chat assistant. In the editor you can specify how to answer "
            "customers and which tools the assistant can use."
        ),
        focus=modal,
    )
    preset = modal.locator("platform-picker-card[value='react']").first
    await expect(preset).to_be_visible(timeout=15_000)
    await preset.click()

    await flows_fill_identity(
        modal,
        name=GREEN_GARDEN_AGENT_NAME,
        description="Помощник интернет-магазина садовых товаров",
    )
    await scenario.step(
        "Заполните название и описание",
        page,
        screenshot_name="create-wizard-fields",
        label_en="Fill in name and description",
        details=(
            "Назовите агента «Помощник Зелёного сада» и опишите, чем он поможет. "
            "Идентификатор создаётся автоматически. Изменить его можно в разделе "
            "«Настроить идентификатор»."
        ),
        details_en=(
            "Name the agent Green Garden Assistant and describe what it does. "
            "An ID is generated automatically. Use Customize ID to change it."
        ),
        focus=modal.locator('[data-field="name"]'),
    )

    await flows_click_platform_button(modal, "Создать", "Create", "Готово", "Done")
    await flows_expect_agent_editor(page)
    await scenario.step(
        "Проверьте нового агента в редакторе",
        page,
        screenshot_name="new-agent-in-editor",
        label_en="Check the new agent in the editor",
        details=(
            "**Демонстрация результата.** Проверьте название агента. В студии задайте инструкции для ответов "
            "и выберите модель. Если открылась схема, выберите единственный блок ответа. Для первой проверки "
            "спросите агента, какие товары есть в магазине.\n\n"
            "**Итог.** Агент создан. После настройки сохраните изменения и проверьте ответ в чате."
        ),
        details_en=(
            "**Result demonstration.** Check the agent name. In Studio, write the response instructions and "
            "select a model. If the graph opens, select the single response block. For a first test, ask the "
            "agent what the store sells.\n\n"
            "**Summary.** The agent has been created. Save the settings and try a message in chat."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="flows",
    tag="getting-started",
    doc_slug="chat-with-lara",
    timeout_seconds=120,
    title="Чат с Lara — помощником платформы",
    description=(
        "**Для чего:** эта инструкция поможет спросить у Lara, как устроена платформа, "
        "не настраивая своего агента.\n\n"
        "**Какие проблемы решает:** новичок не знает, куда обратиться за подсказкой по "
        "Flows и сервисам.\n\n"
        "**Результат:** вы получите ответ Lara в чате."
    ),
    title_en="Chat with Lara — the platform assistant",
    description_en=(
        "**What for:** this guide helps you ask Lara how the platform works without "
        "configuring your own agent.\n\n"
        "**Problems it solves:** a beginner does not know where to get help about Flows "
        "and services.\n\n"
        "**Result:** you get a Lara reply in chat."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_flows_chat_with_lara(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    secrets_service,
    taskiq_worker,
    flows_service,
) -> None:
    _ = secrets_service, taskiq_worker, flows_service, unique_id
    page = ui_page_system
    await page.goto(f"{flows_ui.origin}/flows/", wait_until="domcontentloaded")
    await expect(page.locator("flows-home-page")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте главную Flows",
        page,
        screenshot_name="lara-from-home",
        label_en="Open the Flows home page",
        details=(
            "Начните с главной Flows. Отсюда удобно перейти в чат и открыть встроенного "
            "помощника платформы Lara."
        ),
        details_en=(
            "Start from Flows home. From here open chat and launch the built-in Lara "
            "platform assistant."
        ),
        focus=page.locator("flows-home-page .catalog-actions"),
    )

    await flows_e2e_open_lara_chat(page, flows_ui)
    drawer = page.locator("flow-ui-drawer").first
    chat = page.locator('platform-flow-ui[flow-id="lara"]').first
    await expect(chat).to_be_attached(timeout=30_000)
    await expect(drawer).to_have_attribute("open", "", timeout=15_000)
    await scenario.step(
        "Откройте чат Lara из шапки",
        page,
        screenshot_name="lara-chat-opened",
        label_en="Open Lara chat from the header",
        details=(
            "Откройте чат Flows и нажмите кнопку Lara (иконка AI в шапке). Откроется "
            "встроенный помощник платформы — он отвечает на вопросы о продукте, а не о "
            "заказах магазина."
        ),
        details_en=(
            "Open Flows chat and click the Lara button (AI icon in the header). The "
            "built-in platform assistant opens — it answers product questions, not store "
            "orders."
        ),
        focus=drawer,
    )

    await flows_seed_mock_llm(
        [
            {
                "type": "text",
                "content": (
                    "Lara: Skills — это библиотека процедур для агентов. "
                    "Откройте раздел Skills в Flows."
                ),
            },
        ]
    )
    await scenario.step(
        "Подготовьте вопрос про платформу",
        page,
        screenshot_name="lara-ready-to-ask",
        label_en="Prepare a platform question",
        details=(
            "Сформулируйте простой вопрос, например про Skills. Lara отвечает в drawer "
            "помощника платформы."
        ),
        details_en=(
            "Ask a simple question, for example about Skills. Lara replies in the "
            "platform assistant drawer."
        ),
        focus=None,
    )

    await flows_chat_send_message(
        page,
        "Где библиотека Skills?",
        chat_selector='platform-flow-ui[flow-id="lara"]',
    )
    reply = chat.get_by_text(re.compile(r"Skills|процедур", re.I), exact=False).first
    await expect(reply).to_be_visible(timeout=60_000)
    await scenario.step(
        "Прочитайте ответ Lara",
        page,
        screenshot_name="lara-answered",
        label_en="Read Lara's reply",
        details=(
            "**Демонстрация результата.** В drawer виден ответ Lara про Skills — "
            "помощник платформы работает.\n\n"
            "**Итог.** Вы умеете открывать Lara и задавать вопросы о платформе."
        ),
        details_en=(
            "**Result demonstration.** The drawer shows Lara's reply about Skills — "
            "the platform assistant works.\n\n"
            "**Summary.** You can open Lara and ask platform questions."
        ),
        focus=None,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_lara_is_attached_in_all_platform_spa_shells(
    ui_page_system: Page,
    frontend_ui: AppUI,
    crm_ui: AppUI,
    flows_ui: AppUI,
    sync_ui: AppUI,
    rag_ui: AppUI,
    office_ui: AppUI,
    worktracker_ui: AppUI,
) -> None:
    page = ui_page_system
    # LitServe UI — только company system (AuthMiddleware); worker-компании UI E2E сюда не входят.
    matrix = [
        (frontend_ui, "frontend-app", "console", "/settings"),
        (crm_ui, "crm-app", "crm", None),
        (flows_ui, "flows-app", "flows", "/flows/"),
        (sync_ui, "sync-app", "sync", None),
        (rag_ui, "rag-app", "documents", None),
        (office_ui, "office-app", "documents", None),
        (worktracker_ui, "worktracker-app", "worktracker", None),
    ]
    for app_ui, shell_selector, branch_id, path_override in matrix:
        if path_override is None:
            await app_ui.open(page)
        else:
            await page.goto(f"{app_ui.origin}{path_override}", wait_until="domcontentloaded")
        await expect(page.locator(shell_selector)).to_be_visible(timeout=30_000)
        chat = page.locator(f'platform-flow-ui[flow-id="lara"][branch-id="{branch_id}"]').first
        await expect(chat).to_be_attached(timeout=30_000)
