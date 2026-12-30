"""External site against the shared Frontend and Flows stack. API coverage lives in test_embed_stream."""

from __future__ import annotations

import json
import re

import pytest
from playwright.async_api import Page, expect

from tests.fixtures.embed_e2e import EmbedFlow
from tests.ui.e2e.embed_host import EmbedSite
from tests.ui.scenario_doc import ScenarioRecorder

# Контент витрины «Зелёный сад» для doc-сценария: скриншоты инструкции должны
# показывать виджет на реальной странице магазина, а не на пустом хосте.
_STOREFRONT_BODY_HTML = """
<style>
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #f7f9f6; color: #23301f; }
  .sg-header { display: flex; align-items: center; gap: 32px; padding: 18px 48px; background: #fff; border-bottom: 1px solid #e4eadf; }
  .sg-logo { font-size: 22px; font-weight: 700; color: #2f6b2f; }
  .sg-nav { display: flex; gap: 24px; font-size: 14px; color: #4a5a44; }
  .sg-hero { padding: 48px; background: linear-gradient(135deg, #eaf4e4, #d8ead4); }
  .sg-hero h1 { margin: 0 0 12px; font-size: 34px; }
  .sg-hero p { margin: 0; font-size: 16px; color: #4a5a44; max-width: 560px; }
  .sg-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 24px; padding: 40px 48px; }
  .sg-card { background: #fff; border-radius: 14px; overflow: hidden; border: 1px solid #e4eadf; }
  .sg-photo { height: 140px; }
  .sg-card-body { padding: 16px 18px 20px; }
  .sg-card-name { font-size: 16px; font-weight: 600; }
  .sg-card-price { margin-top: 6px; font-size: 15px; color: #2f6b2f; font-weight: 700; }
</style>
<header class="sg-header">
  <div class="sg-logo">Зелёный сад</div>
  <nav class="sg-nav"><span>Каталог</span><span>Доставка</span><span>О нас</span><span>Контакты</span></nav>
</header>
<section class="sg-hero">
  <h1>Свежие цветы и растения с доставкой</h1>
  <p>Букеты на каждый день, комнатные растения и подарочные композиции. Собираем заказ за 30 минут.</p>
</section>
<main class="sg-grid">
  <div class="sg-card"><div class="sg-photo" style="background: linear-gradient(135deg, #f2c4ce, #e8a2b4);"></div>
    <div class="sg-card-body"><div class="sg-card-name">Букет «Весенний»</div><div class="sg-card-price">2 900 ₽</div></div></div>
  <div class="sg-card"><div class="sg-photo" style="background: linear-gradient(135deg, #b8d9a8, #8fc07a);"></div>
    <div class="sg-card-body"><div class="sg-card-name">Фикус Бенджамина</div><div class="sg-card-price">3 400 ₽</div></div></div>
  <div class="sg-card"><div class="sg-photo" style="background: linear-gradient(135deg, #f4e2b8, #e8c87e);"></div>
    <div class="sg-card-body"><div class="sg-card-name">Набор «Солнечный»</div><div class="sg-card-price">4 200 ₽</div></div></div>
</main>
"""


async def _assert_linnex_flow_ui_host_api(page: Page) -> None:
    state = await page.evaluate(
        """async () => {
            const api = window.linnexFlowUI;
            const host = api.element;
            if (host.updateComplete) {
                await host.updateComplete;
            }
            api.setTheme('light');
            api.setMetadataHooks(() => ({ page_url: 'https://shop.example' }));
            let themeThrew = false;
            try {
                api.setTheme('neon');
            } catch (_error) {
                themeThrew = true;
            }
            return {
                embedId: api.embedId,
                presentation: api.presentation,
                theme: host.config.theme,
                hooksOk: typeof host.config.getExtraMetadataVariables === 'function',
                themeThrew,
            };
        }"""
    )
    assert state["presentation"] == "drawer"
    assert state["theme"] == "light"
    assert state["hooksOk"] is True
    assert state["themeThrew"] is True


async def _dispatch_toggle(page: Page, event_name: str, *, open_panel: bool) -> None:
    await page.evaluate(
        """({ eventName, openPanel }) => {
            window.dispatchEvent(new CustomEvent(eventName, { detail: { open: openPanel } }));
        }""",
        {"eventName": event_name, "openPanel": open_panel},
    )


async def _exercise_all_host_api(
    page: Page,
    *,
    expected_embed_id: str,
    presentation: str,
) -> None:
    state = await page.evaluate(
        """async ({ expectedEmbedId, presentation }) => {
            const api = window.linnexFlowUI;
            const host = api.element;
            if (host.updateComplete) {
                await host.updateComplete;
            }
            const flowUi = host.shadowRoot.querySelector('platform-flow-ui');
            const threw = (fn) => {
                try {
                    fn();
                    return false;
                } catch (_error) {
                    return true;
                }
            };
            const snippet = {
                embedId: api.embedId,
                presentation: api.presentation,
                theme: flowUi.theme,
                locale: flowUi.locale,
                credentials: flowUi.credentials,
                companyId: flowUi.getAttribute('company-id'),
                voiceBaseUrl: flowUi.getAttribute('voice-base-url'),
                platformUiOrigin: flowUi.getAttribute('platform-ui-origin'),
                position: host.getAttribute('data-embed-position'),
            };
            api.setTheme('dark');
            const themeDark = flowUi.theme;
            api.setTheme('auto');
            const themeAuto = flowUi.theme;
            api.setTheme('light');
            const themeLight = flowUi.theme;
            const themeThrew = threw(() => api.setTheme('neon'));
            api.setLocale('ru');
            const localeRu = flowUi.locale;
            api.setLocale('en');
            const localeEn = flowUi.locale;
            const localeThrew = threw(() => api.setLocale('de'));
            api.setAssistantTitle('Shop support');
            const title = flowUi.assistantTitle;
            const titleThrew = threw(() => api.setAssistantTitle(''));
            let launcherOn = null;
            let launcherOff = null;
            let launcherThrew = null;
            let launcherPageThrew = null;
            if (presentation === 'drawer') {
                api.setLauncherVisible(true);
                launcherOn = host.config.showLauncher;
                api.setLauncherVisible(false);
                launcherOff = host.config.showLauncher;
                launcherThrew = threw(() => api.setLauncherVisible('no'));
            } else {
                launcherPageThrew = threw(() => api.setLauncherVisible(true));
            }
            api.setToggleEventName('site-chat-open');
            const toggleName = host.config.toggleEventName;
            const toggleThrew = threw(() => api.setToggleEventName(''));
            window.__embedAuthCalls = 0;
            const previousAuth = host.config.getRequestHeaders;
            api.setAuthProvider(() => {
                window.__embedAuthCalls += 1;
                return previousAuth();
            });
            const authThrew = threw(() => api.setAuthProvider(null));
            api.setMetadataHooks(() => ({
                page_url: 'https://shop.example/cart',
                cart_id: 'c1',
            }));
            const metaThrew = threw(() => api.setMetadataHooks(null));
            if (host.updateComplete) {
                await host.updateComplete;
            }
            return {
                snippet,
                expectedEmbedId,
                themeDark,
                themeAuto,
                themeLight,
                themeThrew,
                localeRu,
                localeEn,
                localeThrew,
                title,
                titleThrew,
                launcherOn,
                launcherOff,
                launcherThrew,
                launcherPageThrew,
                toggleName,
                toggleThrew,
                authThrew,
                metaThrew,
            };
        }""",
        {"expectedEmbedId": expected_embed_id, "presentation": presentation},
    )
    assert state["snippet"]["embedId"] == expected_embed_id
    assert state["snippet"]["presentation"] == presentation
    assert state["themeDark"] == "dark"
    assert state["themeAuto"] == "auto"
    assert state["themeLight"] == "light"
    assert state["themeThrew"] is True
    assert state["localeRu"] == "ru"
    assert state["localeEn"] == "en"
    assert state["localeThrew"] is True
    assert state["title"] == "Shop support"
    assert state["titleThrew"] is True
    if presentation == "drawer":
        assert state["launcherOn"] is True
        assert state["launcherOff"] is False
        assert state["launcherThrew"] is True
        assert state["snippet"]["position"] == "bottom-left"
    else:
        assert state["launcherPageThrew"] is True
    assert state["toggleName"] == "site-chat-open"
    assert state["toggleThrew"] is True
    assert state["authThrew"] is True
    assert state["metaThrew"] is True


def _assert_a2a_variables(a2a_bodies: list[str], *, page_url: str, cart_id: str) -> None:
    assert a2a_bodies, "embed должен отправить A2A POST"
    matched: dict[str, object] | None = None
    for raw in a2a_bodies:
        payload = json.loads(raw)
        variables = payload.get("params", {}).get("metadata", {}).get("variables")
        if isinstance(variables, dict) and variables.get("page_url") == page_url:
            matched = variables
            break
    assert matched is not None, f"metadata.variables не найдены в A2A: {a2a_bodies}"
    assert matched["cart_id"] == cart_id


@pytest.mark.timeout(15)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_embed_autoload_script_mounts_chat_and_streams_reply(
    embed_site: EmbedSite,
    page: Page,
    embed_stream: EmbedFlow,
    unique_id: str,
) -> None:
    user_line = f"browser-embed-msg-{unique_id}"
    async with embed_site.open(embed_stream) as site:
        await _assert_linnex_flow_ui_host_api(page)
        drawer = page.locator("flow-ui-drawer")
        await expect(drawer).to_be_attached(timeout=5_000)
        await site.open_launcher()
        site.assert_platform_assets()
        bar = drawer.locator(".topbar")
        await expect(drawer.locator(".greeting-title")).to_be_visible()
        await expect(bar.locator(".brand-label")).to_have_count(0)
        await site.expect_echo(user_line)
        await expect(bar.locator(".brand-label")).to_be_visible()
        message = drawer.get_by_text(user_line, exact=True)
        for width, height in ((1440, 1024), (768, 1024), (390, 844), (320, 640)):
            await page.set_viewport_size({"width": width, "height": height})
            await expect(message).to_be_visible()
            bar_box = await bar.bounding_box()
            message_box = await message.bounding_box()
            assert bar_box and message_box
            assert bar_box["y"] + bar_box["height"] <= message_box["y"]


@pytest.mark.scenario(
    service="flows",
    tag="api",
    doc_slug="embed-agent-on-site",
    title="Встраиваем агента на сайт",
    description=(
        "**Для чего:** Настройте чат на сайте и получите код для вставки на страницу.\n\n"
        "**Какие проблемы решает:** гостевая ссылка открывает отдельную страницу, а нужен чат прямо "
        "на витрине «Зелёного сада».\n\n"
        "**Результат:** на странице сайта открыт виджет чата и получен ответ агента."
    ),
    title_en="Embed the agent on a site",
    description_en=(
        "**What for:** Set up a website chat and get the code to embed it on a page.\n\n"
        "**Problems it solves:** a guest link opens a separate page, but you need chat on the Green "
        "Garden storefront itself.\n\n"
        "**Result:** the site page shows the chat widget and receives an agent reply."
    ),
)
@pytest.mark.timeout(120)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_flows_embed_agent_on_site(
    embed_site: EmbedSite,
    scenario: ScenarioRecorder,
    page: Page,
    embed_stream: EmbedFlow,
    unique_id: str,
) -> None:
    user_line = f"embed-site-{unique_id}"
    async with embed_site.open(embed_stream, body_html=_STOREFRONT_BODY_HTML) as site:
        await scenario.step(
            "Подготовьте страницу сайта со скриптом",
            page,
            screenshot_name="embed-host-ready",
            focus=None,
            label_en="Prepare the site page with the script",
            details=(
                "На сайт магазина добавьте snippet autoload-скрипта с id виджета. "
                "Чат смонтируется на внешней странице витрины."
            ),
            details_en=(
                "Add the autoload script snippet with the widget id to the store site. "
                "Chat mounts on the external storefront page."
            ),
        )
        await expect(page.locator("flow-ui-drawer")).to_be_attached(timeout=5_000)
        await site.open_launcher()
        composer = page.locator(
            "flow-ui-drawer platform-flow-ui, platform-flow-ui"
        ).locator('textarea[data-canon="composer"]').first
        await expect(composer).to_be_visible(timeout=8_000)
        await scenario.step(
            "Откройте виджет чата на сайте",
            page,
            screenshot_name="embed-fab-on-host",
            focus=composer,
            label_en="Open the chat widget on the site",
            details=(
                "На странице сайта видна кнопка чата. Нажмите её — откроется диалог "
                "с агентом прямо на витрине."
            ),
            details_en=(
                "The site page shows a chat button. Click it — the agent dialog opens "
                "on the storefront."
            ),
        )

        await site.expect_echo(user_line)
        await scenario.step(
            "Отправьте сообщение агенту",
            page,
            screenshot_name="embed-message-sent",
            focus=composer,
            label_en="Send a message to the agent",
            details=(
                "Введите вопрос в поле сообщения и отправьте его. Виджет передаёт "
                "запрос агенту, не уводя покупателя со страницы магазина."
            ),
            details_en=(
                "Enter a question in the message field and send it. The widget sends "
                "the request to the agent without taking the customer away from the storefront."
            ),
        )
        reply = page.locator("flow-ui-drawer").get_by_text(
            re.compile(rf"embed-ok:{re.escape(user_line)}", re.I)
        ).first
        await expect(reply).to_be_visible(timeout=8_000)
        await scenario.step(
            "Получите ответ агента во встроенном чате",
            page,
            screenshot_name="embed-reply-on-host",
            focus=reply,
            label_en="Get the agent reply in the embedded chat",
            details=(
                "**Демонстрация результата.** Покупатель пишет на сайте магазина и "
                "получает ответ агента во встроенном виджете — это embed, а не "
                "гостевая ссылка.\n\n"
                "**Итог.** Вы умеете создать embed-конфиг и проверить чат на "
                "внешней странице."
            ),
            details_en=(
                "**Result demonstration.** The customer writes on the store site and "
                "gets an agent reply in the embedded widget — this is embed, not a "
                "guest link.\n\n"
                "**Summary.** You can create an embed config and verify chat on an "
                "external page."
            ),
        )


@pytest.mark.timeout(15)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_embed_autoload_toggle_opens_chat_without_launcher(
    embed_site: EmbedSite,
    page: Page,
    embed_stream: EmbedFlow,
    unique_id: str,
) -> None:
    user_line = f"browser-embed-toggle-{unique_id}"
    async with embed_site.open(embed_stream, show_launcher=False) as site:
        fab = page.locator("flow-ui-drawer").locator("button.launcher, button.fab")
        await expect(fab).to_have_count(0, timeout=5_000)
        await page.evaluate(
            """() => {
                window.dispatchEvent(
                    new CustomEvent('linnex-flow-ui-toggle', { detail: { open: true } }),
                );
            }"""
        )
        await site.expect_echo(user_line)
        site.assert_platform_assets()


@pytest.mark.timeout(15)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_embed_autoload_host_proxy_mints_session_token_s2s(
    embed_site: EmbedSite,
    page: Page,
    embed_stream: EmbedFlow,
    unique_id: str,
) -> None:
    user_line = f"browser-embed-proxy-{unique_id}"
    async with embed_site.open(embed_stream, token="proxy") as site:
        await site.open_launcher()
        await site.expect_echo(user_line)
        token_requests = [line for line in site.network_events if "/api/flow-ui-token" in line]
        assert token_requests, "autoload должен запросить /api/flow-ui-token у mock host"


@pytest.mark.timeout(30)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_embed_site_all_live_attrs_host_api_and_message(
    embed_site: EmbedSite,
    page: Page,
    embed_stream: EmbedFlow,
    unique_id: str,
) -> None:
    user_line = f"embed-matrix-{unique_id}"
    toggle_name = "shop-open-chat"
    async with embed_site.open(
        embed_stream,
        show_launcher=False, position="bottom-left", theme="light", locale="en", toggle_event_name=toggle_name,
    ) as site:
        snippet = await page.evaluate(
            """() => {
                const api = window.linnexFlowUI;
                const host = api.element;
                const flowUi = host.shadowRoot.querySelector('platform-flow-ui');
                return {
                    embedId: api.embedId,
                    presentation: api.presentation,
                    theme: flowUi.theme,
                    locale: flowUi.locale,
                    credentials: flowUi.credentials,
                    companyId: flowUi.getAttribute('company-id'),
                    voiceBaseUrl: flowUi.getAttribute('voice-base-url'),
                    platformUiOrigin: flowUi.getAttribute('platform-ui-origin'),
                    position: host.getAttribute('data-embed-position'),
                    launcherCount: host.shadowRoot.querySelectorAll('button.launcher').length,
                };
            }"""
        )
        assert snippet["embedId"] == site.embed_id
        assert snippet["presentation"] == "drawer"
        assert snippet["theme"] == "light"
        assert snippet["locale"] == "en"
        assert snippet["credentials"] == "omit"
        assert snippet["companyId"] == embed_stream.actor.company_id
        assert snippet["voiceBaseUrl"] == f"{site.frontend_origin}/voice"
        assert snippet["platformUiOrigin"] == site.frontend_origin
        assert snippet["position"] == "bottom-left"
        assert snippet["launcherCount"] == 0

        await _dispatch_toggle(page, toggle_name, open_panel=True)
        await expect(
            page.locator("platform-flow-ui").get_by_role("textbox").first
        ).to_be_visible(timeout=5_000)
        await expect(
            page.locator("platform-flow-ui").get_by_role(
                "button", name=re.compile(r"Send")
            ).first
        ).to_be_visible(timeout=5_000)

        await _exercise_all_host_api(page, expected_embed_id=site.embed_id, presentation="drawer")
        await expect(page.locator("flow-ui-drawer").locator("button.launcher")).to_have_count(0)
        title = await page.evaluate(
            """() => window.linnexFlowUI.element.shadowRoot
                .querySelector('platform-flow-ui').assistantTitle"""
        )
        assert title == "Shop support"
        await _dispatch_toggle(page, "site-chat-open", open_panel=False)
        await expect(page.locator("flow-ui-drawer[open]")).to_have_count(0)
        await _dispatch_toggle(page, toggle_name, open_panel=True)
        await expect(page.locator("flow-ui-drawer[open]")).to_have_count(0)
        await _dispatch_toggle(page, "site-chat-open", open_panel=True)
        await expect(page.locator("flow-ui-drawer[open]")).to_have_count(1)
        close_btn = page.locator("platform-flow-ui").get_by_role(
            "button", name=re.compile(r"^Close$")
        )
        await expect(close_btn).to_be_visible()
        last_chrome_label = await page.evaluate(
            """() => {
                const flowUi = window.linnexFlowUI.element.shadowRoot
                    .querySelector('platform-flow-ui');
                const drawerControls = flowUi.shadowRoot.querySelector('.top-actions').lastElementChild;
                const last = drawerControls.shadowRoot.querySelector('button:last-of-type');
                return last.getAttribute('aria-label');
            }"""
        )
        assert last_chrome_label == "Close"
        await close_btn.click()
        await expect(page.locator("flow-ui-drawer[open]")).to_have_count(0)
        await _dispatch_toggle(page, "site-chat-open", open_panel=True)
        await expect(page.locator("flow-ui-drawer[open]")).to_have_count(1)
        await site.expect_echo(user_line)
        auth_calls = await page.evaluate("window.__embedAuthCalls")
        assert auth_calls >= 1
        _assert_a2a_variables(
            site.a2a_bodies,
            page_url="https://shop.example/cart",
            cart_id="c1",
        )
        site.assert_platform_assets()


@pytest.mark.timeout(20)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_embed_page_presentation_streams_reply(
    embed_site: EmbedSite,
    page: Page,
    embed_stream: EmbedFlow,
    unique_id: str,
) -> None:
    user_line = f"embed-page-{unique_id}"
    async with embed_site.open(
        embed_stream,
        show_launcher=False, presentation="page", use_credentials=True,
    ) as site:
        await expect(page.locator("flow-ui-page-host")).to_be_attached(timeout=5_000)
        await expect(page.locator("flow-ui-drawer")).to_have_count(0)
        page_state = await page.evaluate(
            """() => {
                const api = window.linnexFlowUI;
                const flowUi = api.element.shadowRoot.querySelector('platform-flow-ui');
                return {
                    presentation: api.presentation,
                    display: flowUi.getAttribute('display'),
                    credentials: flowUi.credentials,
                    theme: flowUi.theme,
                    locale: flowUi.locale,
                };
            }"""
        )
        assert page_state["presentation"] == "page"
        assert page_state["display"] == "page"
        assert page_state["credentials"] == "include"
        assert page_state["theme"] == "dark"
        assert page_state["locale"] == "ru"
        await _exercise_all_host_api(page, expected_embed_id=site.embed_id, presentation="page")
        await expect(page.locator("platform-flow-ui").locator(".brand-label")).to_have_text(
            "Shop support"
        )
        await site.expect_echo(user_line)
        auth_calls = await page.evaluate("window.__embedAuthCalls")
        assert auth_calls >= 1
        _assert_a2a_variables(
            site.a2a_bodies,
            page_url="https://shop.example/cart",
            cart_id="c1",
        )
        site.assert_platform_assets()


@pytest.mark.timeout(15)
@pytest.mark.asyncio
@pytest.mark.e2e
async def test_embed_missing_token_url_fires_error(
    embed_site: EmbedSite,
    page: Page,
    embed_flow: EmbedFlow,
) -> None:
    await page.add_init_script(
        """
        window.__embedErrorMessage = null;
        window.addEventListener('linnex-flow-ui-error', (event) => {
            window.__embedErrorMessage = event.detail.message;
        });
        """
    )
    async with embed_site.open(embed_flow, token="missing"):
        await page.wait_for_function("window.__embedErrorMessage", timeout=8_000)
        error_message = await page.evaluate("window.__embedErrorMessage")
        assert "data-token-url" in error_message
        assert await page.evaluate("typeof window.linnexFlowUI === 'undefined'")
