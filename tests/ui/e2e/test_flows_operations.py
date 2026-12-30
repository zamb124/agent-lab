"""UI E2E сценарии Flows: публикация, ветки и настройки агента."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.fixtures.llm_runtime import SeedMockLLM
from tests.ui.e2e.flows_e2e_helpers import (
    GREEN_GARDEN_AGENT_NAME,
    GREEN_GARDEN_BRANCH,
    flows_api_create_branch,
    flows_api_create_flow,
    flows_api_get_flow,
    flows_chat_send_message,
    flows_click_platform_button,
    flows_create_branch,
    flows_doc_flow_id,
    flows_e2e_expect_skill_load_chip,
    flows_e2e_open_studio_prompt_section,
    flows_e2e_seed_agent_skill,
    flows_fill_identity,
    flows_interface_canvas_block,
    flows_llm_payload,
    flows_open_chat_page,
    flows_open_editor,
    flows_open_flow_edit_modal,
    flows_open_flow_property_panel,
    flows_open_interface_editor_workspace,
    flows_open_node_editor,
    flows_open_raw_json_modal,
    flows_publish_editor,
    flows_select_branch_tab,
    flows_set_selected_llm_prompt,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_BRANCH_PROMPT = (
    "Ты — помощник «Зелёного сада» в акции «Летние скидки». "
    "Рассказывай про скидки на растения и уточняй город доставки."
)


def _branch_id(unique_id: str) -> str:
    safe = re.sub(r"[^a-z0-9_]+", "_", unique_id.lower()).strip("_")
    if not safe:
        safe = "sale"
    return f"summer_{safe[:24]}"


@pytest.mark.scenario(
    service="flows",
    tag="operations",
    doc_slug="experiment-with-branches",
    title="Экспериментируем в ветке",
    description=(
        "**Для чего:** Создайте отдельную ветку и проверьте изменения до обновления основного "
        "сценария.\n\n"
        "**Какие проблемы решает:** страшно ломать рабочего помощника, когда нужно протестировать "
        "акцию или новый промпт.\n\n"
        "**Результат:** в ветке «Летние скидки» сохранены отдельные изменения."
    ),
    title_en="Experiment in a branch",
    description_en=(
        "**What for:** Create a branch to test changes before updating the main workflow.\n\n"
        "**Problems it solves:** you may hesitate to edit a live assistant when testing a promotion "
        "or a new instruction.\n\n"
        "**Result:** the Summer sale branch keeps its own changes."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_flows_experiment_with_branches(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    flow_id = flows_doc_flow_id("branch_exp", unique_id)
    branch_id = _branch_id(unique_id)
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(
            flow_id,
            name=GREEN_GARDEN_AGENT_NAME,
            prompt="Отвечай как базовый помощник магазина.",
        ),
    )

    page = ui_page_system
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    await scenario.step(
        "Откройте агента в редакторе",
        page,
        screenshot_name="editor-base-branch",
        label_en="Open the agent in the editor",
        details=(
            "В шапке редактора видны вкладки веток. Базовая ветка — это рабочая версия "
            "агента, которую видят пользователи по умолчанию."
        ),
        details_en=(
            "The editor header shows branch tabs. The base branch is the live agent version "
            "users get by default."
        ),
        focus=None,
    )

    await flows_api_create_branch(
        flows_ui.origin,
        auth_token_system,
        flow_id,
        branch_id=branch_id,
        name=GREEN_GARDEN_BRANCH,
    )
    await flows_open_editor(
        page,
        flows_ui,
        flow_id,
        branch_id=branch_id,
        layout="agent",
    )
    await expect(page).to_have_url(
        re.compile(rf"/editor/{re.escape(branch_id)}(?:/|$)"),
        timeout=5_000,
    )
    await scenario.step(
        "Создайте и откройте ветку «Летние скидки»",
        page,
        screenshot_name="branch-created-and-selected",
        label_en="Create and open the Summer sale branch",
        details=(
            "Нажмите «+» рядом с вкладками веток, задайте идентификатор и название акции. "
            "После создания переключитесь на новую вкладку — изменения будут жить только "
            "в этой ветке."
        ),
        details_en=(
            "Click + next to branch tabs, set an identifier and promotion name. After "
            "creation, switch to the new tab — changes stay in this branch only."
        ),
        focus=page.get_by_text(GREEN_GARDEN_BRANCH, exact=True).first,
    )

    await flows_open_node_editor(page, "agent")
    await flows_set_selected_llm_prompt(page, _BRANCH_PROMPT, node_id="agent")
    await scenario.step(
        "Измените инструкцию под акцию",
        page,
        screenshot_name="branch-prompt-updated",
        label_en="Update the instruction for the promotion",
        details=(
            "Откройте ноду ответа и перепишите инструкцию под летнюю акцию. Часть настроек "
            "наследуется из базовой ветки, а текст промпта можно менять локально."
        ),
        details_en=(
            "Open the answer node and rewrite the instruction for the summer promotion. "
            "Some settings inherit from the base branch, while the prompt text can be "
            "changed locally."
        ),
        focus=None,
    )

    await flows_publish_editor(page)
    persisted = await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id)
    base_prompt = persisted["nodes"]["agent"]["prompt"]
    assert "скид" not in str(base_prompt).lower()
    branches = persisted.get("branches")
    if not isinstance(branches, dict) or branch_id not in branches:
        raise AssertionError(f"published flow missing branch {branch_id!r}: {branches!r}")
    branch_cfg = branches[branch_id]
    if not isinstance(branch_cfg, dict):
        raise AssertionError(f"branch config must be object: {branch_cfg!r}")
    branch_nodes = branch_cfg.get("nodes")
    # Merge-override: в ветке только diff; пустой dict = полное наследование базы.
    if not isinstance(branch_nodes, dict):
        raise AssertionError(f"branch nodes must be object: {branch_nodes!r}")
    agent_override = (
        branch_nodes.get("agent") if isinstance(branch_nodes.get("agent"), dict) else None
    )
    if agent_override is None or "скид" not in str(agent_override.get("prompt", "")).lower():
        raise AssertionError(
            f"branch agent prompt override missing скид after publish: nodes={branch_nodes!r}"
        )

    await flows_open_editor(
        page,
        flows_ui,
        flow_id,
        branch_id=branch_id,
        layout="agent",
    )
    await flows_open_node_editor(page, "agent")
    await flows_e2e_open_studio_prompt_section(page)
    prompt_editor = page.locator("flows-agent-focus-studio platform-markdown-editor").first
    await expect(prompt_editor).to_be_visible(timeout=8_000)
    prompt_value = await prompt_editor.evaluate("(el) => String(el.value || '')")
    assert "скид" in prompt_value.lower(), f"reopened branch prompt missing скид: {prompt_value!r}"
    await scenario.step(
        "Опубликуйте ветку и проверьте изоляцию",
        page,
        screenshot_name="branch-published",
        label_en="Publish the branch and verify isolation",
        details=(
            "**Демонстрация результата.** После публикации промпт акции сохранён только в "
            "ветке «Летние скидки», а базовая версия осталась прежней.\n\n"
            "**Итог.** Теперь вы умеете создавать ветку, менять поведение агента в ней и "
            "публиковать эксперимент без риска для основной версии."
        ),
        details_en=(
            "**Result demonstration.** After publishing, the promotion prompt is stored only "
            "in the Summer sale branch while the base version stays unchanged.\n\n"
            "**Summary.** You can now create a branch, change agent behavior there, and "
            "publish experiments without risking the main version."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="flows",
    tag="operations",
    doc_slug="publish-and-operate",
    title="Публикуем и управляем агентом",
    description=(
        "**Для чего:** Опубликуйте версию агента и найдите её в списке доступных запусков.\n\n"
        "**Какие проблемы решает:** после редактирования неясно, как сохранить рабочую версию, "
        "обновить описание и посмотреть диалоги.\n\n"
        "**Результат:** агент опубликован, карточка обновлена, доступны сессии и JSON-конфиг."
    ),
    title_en="Publish and operate the agent",
    description_en=(
        "**What for:** Publish an agent version and locate it among the available runs.\n\n"
        "**Problems it solves:** after editing, it is unclear how to save the live version, update "
        "the description, and review conversations.\n\n"
        "**Result:** the agent is published, the card is updated, and sessions plus JSON config are "
        "available."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_flows_publish_and_operate(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    flow_id = flows_doc_flow_id("operate", unique_id)
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(
            flow_id,
            name=GREEN_GARDEN_AGENT_NAME,
            prompt="Отвечай кратко о доставке и оплате.",
            description="Черновик до публикации",
        ),
    )

    page = ui_page_system
    await flows_open_editor(page, flows_ui, flow_id, layout="agent")
    await flows_set_selected_llm_prompt(page, "Уточни город и расскажи об условиях доставки.")
    await flows_publish_editor(page)
    await scenario.step(
        "Опубликуйте агента",
        page,
        screenshot_name="agent-published",
        label_en="Publish the agent",
        details=(
            "Нажмите «Опубликовать» в шапке редактора. После этого пользовательский чат, "
            "API и гостевые ссылки используют сохранённую версию."
        ),
        details_en=(
            "Click Publish in the editor header. After that, user chat, API, and guest links "
            "use the saved version."
        ),
        focus=None,
    )

    modal = await flows_open_flow_edit_modal(page)
    await flows_fill_identity(
        modal,
        name="Помощник Зелёного сада — опубликован",
        description="Помогает покупателям с заказами, доставкой и возвратами.",
    )
    await scenario.step(
        "Измените название и описание",
        page,
        screenshot_name="agent-card-settings",
        label_en="Edit the name and description",
        details=(
            "Откройте «Настройки агента». Напишите, с чем помогает агент, чтобы его "
            "было легче найти в каталоге. Здесь же можно загрузить обложку."
        ),
        details_en=(
            "Open Agent settings. Describe what the agent helps with so people can "
            "find it in the catalog. You can also upload a cover here."
        ),
        focus=modal.locator('[data-field="description"]'),
    )
    await flows_click_platform_button(modal, "Save", "Сохранить")
    await expect(modal).to_be_hidden(timeout=30_000)
    await page.goto(f"{flows_ui.origin}/flows/", wait_until="domcontentloaded")
    card = (
        page.locator("flows-home-page .flow-card")
        .filter(has_text=flow_id)
        .filter(has_text="Помощник Зелёного сада — опубликован")
    )
    await expect(card).to_be_visible(timeout=15_000)
    await scenario.step(
        "Проверьте карточку агента",
        page,
        screenshot_name="agent-card-updated",
        label_en="Check the updated agent card",
        details=(
            "Нажмите «Сохранить» и откройте «Обзор». Найдите агента по новому названию "
            "и проверьте описание."
        ),
        details_en=(
            "Click Save and open Overview. Find the agent by its new name "
            "and check the description."
        ),
        focus=card,
    )

    await (
        page.locator("flows-home-page page-header")
        .get_by_role("button", name=re.compile(r"Сессии|Sessions"))
        .click()
    )
    sessions = page.locator("flows-sessions-modal")
    await expect(sessions.locator("table")).to_be_visible(timeout=15_000)
    await scenario.step(
        "Откройте список сессий",
        page,
        screenshot_name="sessions-modal-opened",
        label_en="Open the sessions list",
        details=(
            "На странице «Обзор» нажмите «Сессии». Найдите диалоги нужного агента "
            "по названию и дате."
        ),
        details_en=("In Overview, click Sessions. Find conversations by agent and date."),
        focus=sessions.locator("table"),
    )

    await page.keyboard.press("Escape")
    await expect(sessions).to_be_hidden(timeout=10_000)
    await card.locator('[data-action="edit-flow"] button').click()
    await expect(page.locator("flows-editor-header")).to_be_visible(timeout=15_000)
    json_modal = await flows_open_raw_json_modal(page)
    await expect(json_modal.locator("flows-code-editor").first).to_be_visible(timeout=30_000)
    saved = await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id)
    assert saved["name"] == "Помощник Зелёного сада — опубликован"
    await scenario.step(
        "Выгрузите JSON-конфигурацию",
        page,
        screenshot_name="raw-json-export",
        label_en="Export the JSON configuration",
        details=(
            "**Демонстрация результата.** Закройте сессии, нажмите «Изменить» на карточке агента и откройте "
            "JSON в меню редактора. Перед выгрузкой проверьте название агента в конфигурации.\n\n"
            "**Итог.** У опубликованного агента доступны история сессий и конфигурация для выгрузки."
        ),
        details_en=(
            "**Result demonstration.** Close Sessions, click Edit on the agent card, and open JSON from the "
            "editor menu. Check the agent name in the configuration before downloading.\n\n"
            "**Summary.** The published agent has a session history and an exportable configuration."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="flows",
    tag="operations",
    doc_slug="voice-and-limits",
    title="Настраиваем голос и лимиты",
    description=(
        "**Для чего:** Ограничьте время работы агента и выберите голос для одной ветки.\n\n"
        "**Какие проблемы решает:** настройки речи можно проверить без звонка.\n\n"
        "**Результат:** лимит установлен на две минуты, настройки голоса открыты в ветке."
    ),
    title_en="Configure voice and limits",
    description_en=(
        "**Purpose:** Set a run time limit and choose a voice for one branch.\n\n"
        "**Problems solved:** review speech settings without placing a call.\n\n"
        "**Result:** the two-minute limit is set and speech settings are open in the branch."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_flows_voice_and_limits(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    flow_id = flows_doc_flow_id("voice_limits", unique_id)
    branch_id = _branch_id(unique_id)
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(
            flow_id,
            name=GREEN_GARDEN_AGENT_NAME,
            prompt="Отвечай кратко.",
        ),
    )

    page = ui_page_system
    await flows_open_editor(page, flows_ui, flow_id)
    panel = await flows_open_flow_property_panel(page)
    timeout_field = (
        panel.locator("platform-field")
        .filter(has_text=re.compile(r"Таймаут|Timeout", re.I))
        .first.locator("input")
    )
    await timeout_field.fill("120")
    await timeout_field.press("Tab")
    await expect(timeout_field).to_have_value("120")
    await scenario.step(
        "Откройте лимиты и речь агента",
        page,
        screenshot_name="flow-limits-panel",
        label_en="Open agent limits and speech",
        details=(
            "На схеме откройте «Лимиты и речь» в левой колонке. Введите 120 в поле "
            "таймаута и нажмите Tab. Значение указано в секундах и действует на агента."
        ),
        details_en=(
            "In the graph editor, select Limits and speech on the left. Enter 120 in the timeout field "
            "and press Tab. The value is and applies to the agent."
        ),
        focus=None,
    )

    speech_title = panel.get_by_role(
        "heading", name=re.compile(r"Синтез речи|Text to speech", re.I)
    )
    await expect(speech_title).to_be_visible(timeout=30_000)
    await speech_title.scroll_into_view_if_needed()
    await scenario.step(
        "Проверьте блок настроек речи",
        page,
        screenshot_name="speech-settings-visible",
        label_en="Review the speech settings block",
        details=(
            "В разделе «Синтез речи» проверьте провайдера ответа. Если оставить поле пустым, "
            "агент использует настройки компании. Распознавание речи отвечает за входящее аудио."
        ),
        details_en=(
            "Check the provider in Text to speech. Leave it empty to use company settings. "
            "Speech recognition controls the incoming audio."
        ),
        focus=speech_title,
    )

    await panel.locator('[data-action="close-settings"] button').click()
    await expect(panel).to_be_hidden()
    await flows_create_branch(page, branch_id, GREEN_GARDEN_BRANCH)
    await flows_select_branch_tab(page, re.escape(GREEN_GARDEN_BRANCH))
    branch_tab = page.get_by_role(
        "button",
        name=re.compile(rf"^{re.escape(GREEN_GARDEN_BRANCH)}$", re.I),
    ).first
    await expect(branch_tab).to_be_visible(timeout=3_000)
    await scenario.step(
        "Создайте ветку для отдельных настроек",
        page,
        screenshot_name="branch-tab-created",
        label_en="Create a branch for separate settings",
        details=(
            "Закройте панель крестиком. Добавьте ветку «Летние скидки» и переключитесь на неё. "
            "Для ветки можно выбрать другой профиль речи."
        ),
        details_en=(
            "Close the panel. Add the Summer sale branch and switch to it. "
            "You can set a different speech profile for this branch."
        ),
        focus=branch_tab,
    )

    branch_panel = await flows_open_flow_property_panel(page)
    branch_speech = branch_panel.get_by_text(re.compile(r"Речь ветки|Branch speech", re.I)).first
    await expect(branch_speech).to_be_visible(timeout=30_000)
    await branch_speech.scroll_into_view_if_needed()
    await scenario.step(
        "Проверьте настройки голоса для ветки",
        page,
        screenshot_name="branch-speech-override",
        label_en="Check the branch voice settings",
        details=(
            "**Демонстрация результата.** Снова откройте «Лимиты и речь» и прокрутите до раздела «Речь "
            "ветки». Чтобы использовать голос агента, оставьте «Как у агента». Для отдельного голоса выберите "
            "провайдера в разделе ветки. Публикуйте изменения после проверки.\n\n"
            "**Итог.** Лимит времени задан для агента. Для каждой ветки можно выбрать свой голос."
        ),
        details_en=(
            "**Result demonstration.** Reopen Limits and speech and scroll to Branch speech. Keep Use agent "
            "settings to inherit the agent’s voice. To use a different voice, choose a provider in the branch "
            "section. Review your changes before publishing.\n\n"
            "**Summary.** The time limit applies to the agent. Each branch can have its own voice."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="flows",
    tag="operations",
    doc_slug="chat-settings-for-customers",
    title="Настройки чата для покупателей",
    description=(
        "**Для чего:** Решите, нужно ли показывать покупателю, когда агент использует навык.\n\n"
        "**Какие проблемы решает:** чипы процедур отвлекают клиента или, наоборот, нужны для "
        "прозрачности — рычаг в настройках чата.\n\n"
        "**Результат:** параметр показа активаций Skills переключён и проверен в чате."
    ),
    title_en="Chat settings for customers",
    description_en=(
        "**What for:** Choose whether customers can see when an agent uses a skill.\n\n"
        "**Problems it solves:** procedure chips distract customers or, conversely, are needed for "
        "transparency — the toggle lives in chat settings.\n\n"
        "**Result:** the Skill activation visibility setting is toggled and verified in chat."
    ),
    timeout_seconds=120,
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_flows_chat_settings_for_customers(
    mock_llm_redis: SeedMockLLM,
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    secrets_service,
    taskiq_worker,
    flows_service,
) -> None:
    _ = secrets_service, taskiq_worker, flows_service
    skill_id = f"chat-set-{unique_id[:8]}".lower().replace("_", "-")
    skill_name = skill_id
    await flows_e2e_seed_agent_skill(
        flows_ui.origin,
        auth_token_system,
        agent_skill_id=skill_id,
        name=skill_id,
        description="For chat skill-load chip checks",
        body_markdown="# Return\n\n1. Ask for the order id.\n",
    )
    flow_id = flows_doc_flow_id("chat_settings", unique_id)
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(
            flow_id,
            name=GREEN_GARDEN_AGENT_NAME,
            prompt="Помогай с возвратами.",
            agent_skills=[skill_id],
        ),
    )

    page = ui_page_system
    await flows_open_interface_editor_workspace(page, flows_ui, flow_id)
    await flows_interface_canvas_block(page, "conversation").click()
    model = page.locator(
        'flows-interface-properties-panel [data-setting="show_model"]'
    ).get_by_role("switch")
    await expect(model).to_be_checked()
    await model.click()
    await expect(model).not_to_be_checked()
    toggle = page.locator(
        'flows-interface-properties-panel [data-setting="show_skill_loads"]'
    ).get_by_role("switch")
    await expect(toggle).to_be_visible(timeout=10_000)
    if await toggle.is_checked():
        await toggle.click()
        await expect(toggle).not_to_be_checked()
    await toggle.click()
    await expect(toggle).to_be_checked()
    await scenario.step(
        "Включите показ активаций Skills",
        page,
        screenshot_name="skill-loads-enabled",
        label_en="Enable Skill activation chips",
        details=(
            "В разделе Interface выберите блок диалога и включите показ активации "
            "Skills. Покупатель увидит чипы загруженных процедур."
        ),
        details_en=(
            "In Interface select the conversation block and enable Skill activation chips. "
            "Customers will see chips for loaded procedures."
        ),
        focus=toggle,
    )

    await flows_publish_editor(page)
    await scenario.step(
        "Сохраните и опубликуйте агента",
        page,
        screenshot_name="chat-settings-published",
        label_en="Save and publish the agent",
        details=(
            "Сохраните карточку и опубликуйте черновик — настройка чата попадёт в рабочую версию."
        ),
        details_en=(
            "Save the card and publish the draft so the chat setting applies to the live version."
        ),
        focus=None,
    )

    await flows_open_chat_page(page, flows_ui, flow_id)
    chat = page.locator("flows-chat-page platform-flow-ui").first
    await expect(chat).to_be_visible(timeout=30_000)
    await mock_llm_redis(
        [
            {
                "type": "tool_call",
                "tool": "load_agent_skill",
                "args": {"agent_skill_id": skill_id},
            },
            {"type": "text", "content": "Приняли заявку на возврат."},
        ]
    )
    await flows_chat_send_message(page, "Нужен возврат заказа")
    chip = await flows_e2e_expect_skill_load_chip(page, skill_name)
    await expect(chip).to_be_visible(timeout=5_000)
    await expect(chat.get_by_text("Приняли заявку на возврат.", exact=True)).to_be_visible()
    await expect(chat.locator(".chat-model")).to_have_count(0)
    await scenario.step(
        "Проверьте чат с видимыми чипами",
        page,
        screenshot_name="chat-with-skill-chips",
        label_en="Check chat with visible chips",
        details=(
            "Задайте вопрос о возврате — в ленте появится чип активации Skill. Так "
            "покупатель видит, какая процедура сработала."
        ),
        details_en=(
            "Ask about a return — a Skill activation chip appears in the feed so the "
            "customer sees which procedure ran."
        ),
        focus=chip,
    )

    await flows_open_interface_editor_workspace(page, flows_ui, flow_id)
    await flows_interface_canvas_block(page, "conversation").click()
    await expect(toggle).to_be_checked()
    await expect(model).not_to_be_checked()
    await toggle.click()
    await expect(toggle).not_to_be_checked()
    await flows_publish_editor(page)
    await scenario.step(
        "Выключите показ чипов и опубликуйте снова",
        page,
        screenshot_name="skill-loads-disabled",
        label_en="Disable chips and publish again",
        details=(
            "**Демонстрация результата.** Отключите показ активаций Skills и опубликуйте — "
            "чат для покупателей станет без чипов процедур.\n\n"
            "**Итог.** Вы умеете включать и выключать видимость активаций Skills в "
            "настройках чата."
        ),
        details_en=(
            "**Result demonstration.** Turn off Skill activation chips and publish — "
            "customer chat hides procedure chips.\n\n"
            "**Summary.** You can toggle Skill activation visibility in chat settings."
        ),
        focus=None,
    )
