"""Обёртка Playwright (async) над реестром SERVICE_UI_REGISTRY: открытие SPA и проверка shell."""

from __future__ import annotations

import re
import uuid
from typing import Literal

from playwright.async_api import Locator, Page, expect
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from tests.ui.apps import ServiceUiSpec
from tests.ui.e2e_worker import resolve_ui_e2e_host_subdomain


class AppUI:
    """Доступ к одному сервису по фиксированному ServiceUiSpec."""

    def __init__(self, spec: ServiceUiSpec) -> None:
        self._spec = spec

    @property
    def spec(self) -> ServiceUiSpec:
        return self._spec

    @property
    def domain(self) -> str:
        # LiveKit RPC, media devices and geolocation need a secure context.
        # Chromium trusts loopback subdomains even on the HTTP test stack.
        return "localhost" if self._spec.secure_context else "lvh.me"

    def company_origin(self, subdomain: str) -> str:
        if subdomain == "system" and self.domain == "localhost" and not self._spec.subdomain_prefix:
            return self.apex_origin
        return f"http://{subdomain}.{self.domain}:{self._spec.port}"

    @property
    def origin(self) -> str:
        return self.company_origin(resolve_ui_e2e_host_subdomain(self._spec.subdomain_prefix))

    @property
    def apex_origin(self) -> str:
        """Origin платформы без company subdomain: публичный landing и system-виджеты."""
        return f"http://{self.domain}:{self._spec.port}"

    def spa_url(self) -> str:
        path = self._spec.spa_path
        if not path.startswith("/"):
            raise ValueError(f"spa_path must start with /: {path!r}")
        return f"{self.origin}{path}"

    async def open(self, page: Page, *, wait_until: Literal["commit", "domcontentloaded", "load", "networkidle"] = "domcontentloaded") -> None:
        await page.goto(self.spa_url(), wait_until=wait_until)

    async def expect_shell(self, page: Page, *, timeout_ms: int = 30_000) -> None:
        await expect(page.locator(self._spec.shell_selector)).to_be_visible(timeout=timeout_ms)
        if self._spec.title is not None:
            await expect(page).to_have_title(self._spec.title, timeout=timeout_ms)


async def dismiss_cookie_banner(page: Page, *, optional: bool = False) -> None:
    """Public pages mount the dialog once the site bundle has loaded."""
    panel = page.locator("cookie-consent-banner .panel")
    if not optional:
        await expect(panel).to_be_attached(timeout=10_000)
    if await panel.is_visible():
        await panel.locator("button[data-necessary]").click()
        await expect(panel).to_be_hidden(timeout=10_000)


async def ui_click_and_wait_bus_op(
    page: Page,
    button: Locator,
    op_name: str,
    *,
    timeout_ms: int = 30_000,
) -> None:
    """Клик по кнопке ws-transport op + ожидание ``<op>/succeeded`` на bus.

    Команды ``transport: 'ws'`` идут через Centrifugo RPC — HTTP-зеркала для
    expect_response нет. Исход проверяем по событию на ``__PLATFORM_BUS__``.
    """
    marker = f"__uiBusOp_{uuid.uuid4().hex}"
    await page.evaluate(
        """(m) => {
            const bus = window.__PLATFORM_BUS__;
            if (!bus || typeof bus.subscribeAny !== 'function') {
                throw new Error('__PLATFORM_BUS__ недоступен для ожидания исхода op');
            }
            window[m] = [];
            bus.subscribeAny((event) => {
                window[m].push(event.type);
                if (event.type.endsWith('/failed')) {
                    window[m].push('detail: ' + JSON.stringify(event.payload));
                }
            });
        }""",
        marker,
    )
    succeeded = f"{op_name}/succeeded"
    failed = f"{op_name}/failed"
    for _attempt in range(2):
        await button.click()
        result: str | None = None
        try:
            handle = await page.wait_for_function(
                """([m, ok, bad]) => {
                    const types = window[m] || [];
                    if (types.includes(bad)) return 'failed';
                    return types.includes(ok) ? 'ok' : false;
                }""",
                arg=[marker, succeeded, failed],
                timeout=timeout_ms,
            )
            result = await handle.json_value()
        except PlaywrightTimeoutError as exc:
            seen = await page.evaluate(f"window[{marker!r}] || []")
            raise AssertionError(
                f"Клик не привёл к {succeeded}: событий на bus нет — {seen}"
            ) from exc
        if result == 'failed':
            seen = await page.evaluate(f"window[{marker!r}] || []")
            # Транспортный отказ (ws_disconnected/timeout) — команда могла
            # не дойти; физически оператор жмёт кнопку ещё раз, когда
            # соединение вернулось. Доменная ошибка повтору не подлежит.
            transport_failed = any(
                "ws_disconnected" in item or '"timeout"' in item
                for item in seen
                if isinstance(item, str) and item.startswith("detail:")
            )
            if transport_failed and _attempt == 0:
                # Старый failed в маркере сработает мгновенно — чистим.
                await page.evaluate(f"window[{marker!r}] = []")
                await ui_wait_ws_open(page)
                continue
            raise AssertionError(f"Операция завершилась {failed}: события bus — {seen}")
        return


async def ui_wait_ws_open(page: Page, *, timeout_ms: int = 30_000) -> None:
    """Дождаться открытия WS-шины (``network.ws.status === 'open'``).

    Команды ``transport: 'ws'`` до подключения стоят в pre-connect очереди
    максимум ``PRE_CONNECT_MAX_WAIT_MS`` (5с) — ввод на холодной странице
    теряет команду. Гейт обязателен перед первым ws-op после навигации.
    """
    await page.wait_for_function(
        """() => {
            const bus = window.__PLATFORM_BUS__;
            if (!bus || typeof bus.getState !== 'function') return false;
            const network = bus.getState().network;
            return Boolean(network && network.ws && network.ws.status === 'open');
        }""",
        timeout=timeout_ms,
    )


async def ui_create_from_header(view: Locator) -> None:
    """The header exposes the same named action with a label or just the icon."""
    action = view.locator('page-header platform-button[slot="actions"][icon="plus"]')
    button = action.get_by_role("button")
    await expect(button).to_have_accessible_name(re.compile(r"\S"))
    await button.click()


def ui_form_submit(modal: Locator) -> Locator:
    """The actual button, so checks include disabled and loading states."""
    return modal.locator(".form-footer [data-form-submit] button")


async def ui_set_platform_field(field: Locator, value: str) -> None:
    """Заполняет ``platform-field``: реальный ввод + ``change``-событие компонента.

    ``platform-field`` может держать скрытые служебные input при смене
    renderer'ов — работаем только с видимым контролом, а затем дублируем
    ``.value`` и ``change``, чтобы состояние компонента гарантированно
    обновилось.
    """
    await expect(field).to_be_visible(timeout=5_000)
    editable = field.locator("input:visible, textarea:visible").first
    if await editable.count() > 0:
        await editable.fill(value)
    await field.evaluate(
        """
        (el, value) => {
            el.value = value;
            if (typeof el.requestUpdate === 'function') el.requestUpdate();
            el.dispatchEvent(new CustomEvent('change', {
                detail: { value },
                bubbles: true,
                composed: true,
            }));
        }
        """,
        value,
    )
    if await editable.count() > 0:
        await expect(editable).to_have_value(value, timeout=5_000)


async def ui_set_locale_ru(page: Page) -> None:
    _ = await page.add_init_script(
        """
        (() => {
            window.localStorage.setItem('platform_locale', 'ru');
            document.cookie = 'language=ru; path=/; SameSite=Lax';
            const setLanguage = () => { document.documentElement.lang = 'ru'; };
            if (document.documentElement) setLanguage();
            else document.addEventListener('DOMContentLoaded', setLanguage, {once: true});
        })();
        """
    )


async def rag_nav(page: Page, index: int, *, page_selector: str) -> None:
    item = page.locator("rag-sidebar .nav-item").nth(index)
    await expect(item).to_be_visible(timeout=10000)
    await item.click()
    await expect(page.locator(page_selector)).to_be_visible(timeout=15000)


def ui_namespace_name(unique_id: str, suffix: str = "ui") -> str:
    safe_suffix = suffix.strip("_")
    return f"ns_{unique_id}_{safe_suffix}" if safe_suffix else f"ns_{unique_id}"
