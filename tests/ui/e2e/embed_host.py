from __future__ import annotations

import html as html_stdlib
import re
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import AsyncIterator, Iterator, Literal, TypedDict, Unpack
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from httpx2 import AsyncClient, Timeout
from playwright.async_api import Page, expect

from tests.fixtures.embed_e2e import EmbedFlow
from tests.fixtures.emulators import EmulatorServer
from tests.ui.harness import AppUI

EMBED_HTTP_TIMEOUT = Timeout(20.0)


@dataclass(frozen=True)
class SessionTokenProxy:
    platform_base_url: str
    embed_id: str
    auth_headers: dict[str, str]


@contextmanager
def external_embed_origin(
    emulator_server: EmulatorServer,
    *,
    html_page_utf8: str,
    token_payload: dict[str, object] | None = None,
    session_token_proxy: SessionTokenProxy | None = None,
) -> Iterator[str]:
    """One listener per worker. The page and its token endpoint share a private mount."""
    if token_payload is not None and session_token_proxy is not None:
        raise ValueError("Choose a token payload or a session proxy")
    app = FastAPI()

    @app.get("/")
    async def page() -> HTMLResponse:
        return HTMLResponse(html_page_utf8)

    @app.post("/api/flow-ui-token")
    async def token(request: Request) -> Response:
        proxy = session_token_proxy
        if proxy is None:
            return JSONResponse(token_payload or {})
        payload = await request.json()
        async with AsyncClient(base_url=proxy.platform_base_url, timeout=EMBED_HTTP_TIMEOUT) as client:
            response = await client.post(
                f"/frontend/api/embed/configs/{proxy.embed_id}/session-token",
                headers=proxy.auth_headers,
                json={
                    "origin": payload["origin"],
                    "expires_in_seconds": payload.get("expires_in_seconds", 300),
                },
            )
        return Response(response.content, status_code=response.status_code, media_type="application/json")

    with emulator_server.serve(app) as url:
        yield url


def build_embed_page_html(
    *,
    script_src: str,
    embed_id: str,
    flows_base: str,
    frontend_origin: str,
    company_id: str,
    show_launcher: bool,
    presentation: str = "drawer",
    position: str = "bottom-right",
    theme: str = "dark",
    locale: str = "ru",
    token_url: str | None = "./api/flow-ui-token",
    token_expires_seconds: str = "300",
    use_credentials: bool = False,
    toggle_event_name: str = "linnex-flow-ui-toggle",
    initial_open: bool = False,
    body_html: str = "",
) -> str:
    launcher_attr = "true" if show_launcher else "false"
    credentials_attr = "true" if use_credentials else "false"
    initial_open_attr = "true" if initial_open else "false"
    token_lines = ""
    if token_url is not None:
        token_lines = (
            f'  data-token-url="{html_stdlib.escape(token_url, quote=True)}"\n'
            f'  data-token-expires-seconds="{html_stdlib.escape(token_expires_seconds, quote=True)}"\n'
        )
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>e2e-embed-host</title><link rel=icon href=data:,></head><body>"
        f"{body_html}"
        '<script type="module"\n'
        f'  src="{html_stdlib.escape(script_src, quote=True)}"\n'
        f'  data-embed-id="{html_stdlib.escape(embed_id, quote=True)}"\n'
        f'  data-presentation="{html_stdlib.escape(presentation, quote=True)}"\n'
        f'  data-position="{html_stdlib.escape(position, quote=True)}"\n'
        f'  data-theme="{html_stdlib.escape(theme, quote=True)}"\n'
        f'  data-locale="{html_stdlib.escape(locale, quote=True)}"\n'
        f'  data-show-launcher="{launcher_attr}"\n'
        f'  data-initial-open="{initial_open_attr}"\n'
        f'  data-flows-base-url="{html_stdlib.escape(flows_base, quote=True)}"\n'
        f'  data-platform-ui-origin="{html_stdlib.escape(frontend_origin, quote=True)}"\n'
        f'{token_lines}'
        f'  data-use-credentials="{credentials_attr}"\n'
        f'  data-toggle-event-name="{html_stdlib.escape(toggle_event_name, quote=True)}"\n'
        f'  data-voice-base-url="{html_stdlib.escape(f"{frontend_origin}/voice", quote=True)}"\n'
        f'  data-company-id="{html_stdlib.escape(company_id, quote=True)}"\n'
        "></script></body></html>"
    )


class PageOptions(TypedDict, total=False):
    presentation: Literal["drawer", "page"]
    position: str
    theme: str
    locale: str
    use_credentials: bool
    toggle_event_name: str
    initial_open: bool
    body_html: str


@dataclass(frozen=True, slots=True)
class MountedEmbed:
    page: Page
    embed_id: str
    frontend_origin: str
    host_origin: str
    errors: list[str]
    network_events: list[str]
    static_urls: list[str]
    a2a_bodies: list[str]

    async def open_launcher(self) -> None:
        fab = self.page.locator("flow-ui-drawer").locator("button.launcher, button.fab").first
        await expect(fab).to_be_visible(timeout=5_000)
        await fab.click()

    async def expect_echo(self, user_line: str) -> None:
        root = self.page.locator(
            "flow-ui-drawer platform-flow-ui, flow-ui-page-host platform-flow-ui, platform-flow-ui"
        ).first
        textarea = root.locator('textarea[data-canon="composer"]').first
        await expect(textarea).to_be_visible(timeout=5_000)
        await textarea.fill(user_line)
        send_btn = root.get_by_role("button", name=re.compile(r"^(Send|Отправить)$")).first
        await expect(send_btn).to_be_enabled(timeout=5_000)
        await send_btn.click()
        try:
            await expect(self.page.get_by_text(f"embed-ok:{user_line}", exact=True)).to_be_visible(timeout=8_000)
        except AssertionError as exc:
            root_text = await root.inner_text(timeout=2_000)
            raise AssertionError(
                "embed браузер: не получен ожидаемый A2A ответ\n"
                f"root_text:\n{root_text}\n\n"
                f"network:\n{chr(10).join(self.network_events) or '<empty>'}\n\n"
                f"errors:\n{chr(10).join(self.errors) or '<empty>'}"
            ) from exc

    def assert_platform_assets(self) -> None:
        assert self.static_urls, "embed chrome должен грузить иконки или лого с platform-ui-origin"
        host = self.host_origin.rstrip("/").rsplit("/", 1)[0]
        for url in self.static_urls:
            assert url.startswith(f"{self.frontend_origin}/static/core/"), url
            assert not url.startswith(f"{host}/static/core/"), url


@dataclass(frozen=True, slots=True)
class EmbedSite:
    server: EmulatorServer
    page: Page
    frontend: AppUI
    flows: AppUI
    unique_id: str

    @asynccontextmanager
    async def open(
        self,
        flow: EmbedFlow,
        *,
        token: Literal["mint", "proxy", "missing"] = "mint",
        assistant_title: str = "E2E embed",
        show_launcher: bool = True,
        **options: Unpack[PageOptions],
    ) -> AsyncIterator[MountedEmbed]:
        """Host a real external page. Delete the config even when mint or navigation fails."""
        origin = f"http://localhost:{self.frontend.spec.port}"
        diagnostics = await attach_embed_page_diagnostics(self.page)
        async with (
            AsyncClient(base_url=origin, follow_redirects=True, timeout=EMBED_HTTP_TIMEOUT) as client,
            flow.using(client) as embeds,
        ):
            embed_id = await embeds.create(
                name=f"Embed browser {self.unique_id}", same_origin=True, theme="dark",
                show_launcher=show_launcher, assistant_title=assistant_title, interface_locale="ru",
            )
            proxy = None
            payload: dict[str, object] | None = None
            if token == "mint":
                payload = {"token": await embeds.token(embed_id, origin=None)}
            elif token == "proxy":
                proxy = SessionTokenProxy(origin, embed_id, flow.actor.headers)
            html = build_embed_page_html(
                script_src=f"{origin}/static/core/lib/embed-flow-ui/flow-ui-embed-autoload.js",
                embed_id=embed_id,
                flows_base=f"http://localhost:{self.flows.spec.port}/flows",
                frontend_origin=origin,
                company_id=flow.actor.company_id,
                show_launcher=show_launcher,
                token_url=None if token == "missing" else "./api/flow-ui-token",
                **options,
            )
            with external_embed_origin(
                self.server, html_page_utf8=html, token_payload=payload, session_token_proxy=proxy,
            ) as host:
                mounted = MountedEmbed(self.page, embed_id, origin, host, *diagnostics)
                await self.page.goto(f"{host}/", wait_until="domcontentloaded", timeout=8_000)
                if token != "missing":
                    await wait_flow_ui_embed(self.page, mounted.errors, mounted.network_events)
                yield mounted
                if token != "missing" and mounted.errors:
                    raise AssertionError("Ошибки страницы Embed\n" + "\n".join(mounted.errors))


_EMBED_HOST_BENIGN_404_PATHS = frozenset({
    "/favicon.ico",
    "/favicon.png",
    "/apple-touch-icon.png",
    "/apple-touch-icon-precomposed.png",
    "/robots.txt",
    "/manifest.json",
})


def _is_benign_embed_host_404(url: str) -> bool:
    path = urlparse(url).path.rstrip("/") or "/"
    return path in _EMBED_HOST_BENIGN_404_PATHS


async def attach_embed_page_diagnostics(
    page: Page,
) -> tuple[list[str], list[str], list[str], list[str]]:
    errors: list[str] = []
    network_events: list[str] = []
    static_urls: list[str] = []
    a2a_bodies: list[str] = []

    def _on_console(msg) -> None:
        if msg.type != "error":
            return
        text = msg.text
        # Chromium не кладёт URL в текст; реальные 404 ловим в response ниже.
        if "Failed to load resource: the server responded with a status of 404" in text:
            return
        errors.append(f"console.{msg.type}: {text} at {urlparse(msg.location['url']).path}")

    def _record_embed_request(req) -> None:
        if "/static/core/assets/" in req.url:
            static_urls.append(req.url)
        if "/api/v1/embed/" in req.url or req.url.endswith("/api/flow-ui-token"):
            network_events.append(f"request {req.method} {req.url}")
        if "/api/v1/embed/" in req.url and req.method == "POST":
            body = req.post_data
            if isinstance(body, str) and body != "":
                a2a_bodies.append(body)

    def _record_embed_response(resp) -> None:
        if resp.status == 404 and not _is_benign_embed_host_404(resp.url):
            errors.append(f"http.404: {resp.url}")
        if "/api/v1/embed/" in resp.url or resp.url.endswith("/api/flow-ui-token"):
            network_events.append(f"response {resp.status} {resp.url}")

    await page.add_init_script(
        """
        window.addEventListener('error', (event) => {
            console.error(
                '[embed-e2e-window-error]',
                event.filename || '<inline>',
                event.lineno || 0,
                event.colno || 0,
                event.message || '',
                event.error && event.error.stack ? event.error.stack : ''
            );
        });
        """
    )

    def _on_pageerror(exc) -> None:
        stack = getattr(exc, "stack", None)
        errors.append(f"pageerror: {exc}\n{stack}" if stack else f"pageerror: {exc}")

    page.on("pageerror", _on_pageerror)
    page.on("console", _on_console)
    page.on("request", _record_embed_request)
    page.on("response", _record_embed_response)
    return errors, network_events, static_urls, a2a_bodies


async def wait_flow_ui_embed(page: Page, errors: list[str], network_events: list[str]) -> None:
    try:
        await page.wait_for_function(
            "typeof window.linnexFlowUI !== 'undefined' && window.linnexFlowUI && window.linnexFlowUI.element",
            timeout=8_000,
        )
        await page.locator("flow-ui-drawer, flow-ui-page-host").first.wait_for(
            state="attached",
            timeout=5_000,
        )
    except Exception as exc:
        raise AssertionError(
            "linnexFlowUI не смонтировался\n"
            f"errors:\n{chr(10).join(errors) or '<empty>'}\n\n"
            f"network:\n{chr(10).join(network_events) or '<empty>'}"
        ) from exc
