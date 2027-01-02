"""Match each visible action to its own persisted result in the current Lara turn."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page, expect

from apps.flows.src.services.tool_preview import requires_review
from apps.flows.tools.builtin_catalog import builtin_tools
from apps.frontend.di import FrontendDi
from core.clients.llm.mock import MockLLMQueuedResponse
from core.i18n import t
from core.models.i18n_models import Language
from core.types import JsonObject
from tests.fixtures.auth import seed_principal
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.flows.agent_skills_harness import (
    ToolReceipt,
    load_skills,
    text_response,
    tool_call,
    tool_json,
    tool_receipts,
)
from tests.sandbox.evidence import FunctionRequest, observe
from tests.ui.e2e.flows_e2e_helpers import (
    flows_chat_send_message,
    flows_chat_wait_reply,
    flows_e2e_open_lara_chat,
    flows_reveal_activity,
)
from tests.ui.e2e_worker import ui_e2e_company_id
from tests.ui.harness import AppUI

LARA_CHAT = 'flow-ui-drawer platform-flow-ui[flow-id="lara"]'


async def check_reply(
    page: Page, names: tuple[str, ...], answer: str, screenshot: Path,
    request: FunctionRequest, *, selector: str = LARA_CHAT,
) -> dict[str, ToolReceipt]:
    chat = page.locator(selector)
    await expect(chat.locator(".typing")).to_have_count(0, timeout=20_000)
    turn = chat.locator("article.task").last
    steps = turn.locator(".fu-chip[data-kind=tool]")
    await flows_reveal_activity(steps.first, timeout=10_000)
    await expect(turn.locator(".fu-chip[data-agent-skill-id]")).to_have_count(0)
    if await turn.locator(".fu-chip[data-status=error]").count():
        _ = await chat.screenshot(path=screenshot, animations="disabled")
        raise AssertionError(await turn.locator(".fu-chip[data-status=error]").all_inner_texts())
    await expect(steps).to_have_count(len(names))
    for index, name in enumerate(names):
        chip = steps.nth(index)
        await expect(chip).to_be_visible()
        await expect(chip).to_have_attribute("data-status", "done")
        await expect(chip).to_contain_text(t(f"flow_ui.tool_title_{name}", Language.RU))
    await expect(chat.locator(".bubble.assistant").last).to_contain_text(answer)
    await steps.first.scroll_into_view_if_needed()
    for chip in await steps.all():
        await expect(chip).to_be_in_viewport()
    _ = await chat.screenshot(path=screenshot, animations="disabled")
    task_id = await turn.get_attribute("data-task-id")
    assert task_id
    receipts = await tool_receipts(ui_e2e_company_id(), task_id)
    scope = "browser" if selector == LARA_CHAT else "configured"
    operations: dict[str, ToolReceipt] = {}
    for receipt in receipts.values():
        name = receipt.name
        assert receipt.status == "ok", name
        if name == "load_agent_skill":
            if "read_agent_skill_reference" in names:
                observe(request, scope, name, screenshot.stem)
            continue
        assert name not in operations
        operations[name] = receipt
        observe(request, scope, name, screenshot.stem)
    assert operations.keys() == set(names)
    return operations


def reviewed_names(commands: dict[str, JsonObject]) -> list[str]:
    catalog = builtin_tools()
    return [
        name for name, args in commands.items()
        if not name.startswith("local_") and requires_review(catalog[name], args)
    ]


async def decide_tools(
    page: Page, selector: str, names: list[str], folder: Path, request: FunctionRequest, *, accept: bool,
    check: Callable[[str], Awaitable[None]] | None = None, turn: int = 0,
    targets: dict[str, dict[str, str | tuple[str, ...]]] | None = None,
) -> None:
    chat = page.locator(selector)
    panel = chat.locator(".tool-review")
    choice = "accept" if accept else "reject"
    for name in names:
        action = panel.locator(f'[data-review="{name}"]')
        await expect(action).to_be_visible(timeout=25_000)
        await expect(action.locator("strong")).to_contain_text(t(f"flow_ui.tool_title_{name}", Language.RU))
        await expect(chat.locator(".composer textarea")).not_to_be_visible()
        await expect(chat.locator(".interrupt-card")).to_have_count(0)
        await expect(action.locator("mark").first).to_be_visible()
        for key, title in (targets or {}).get(name, {}).items():
            subject = action.locator(f'mark[data-target="{key}"]')
            await expect(subject).to_be_visible()
            if isinstance(title, tuple):
                for part in title:
                    await expect(subject).to_contain_text(part)
            else:
                await expect(subject).to_have_text(title)
            await expect(subject).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
            await expect(action.locator("details summary")).to_be_visible()
            await expect(action.locator("details dd").first).not_to_be_visible()
        if name == "mail_connect_personal":
            await expect(action).to_contain_text("***")
        for button in ("accept", "reject"):
            control = panel.locator(f'[data-choice="{button}"]')
            await expect(control).to_be_enabled()
            await expect(control).to_be_in_viewport(ratio=0.99)
        caption = {
            "sheets_clear_values": "Очистить", "sheets_batch_clear_values": "Очистить",
            "documents_delete": "В корзину", "wiki_delete_page": "В корзину", "documents_permanent_delete": "Удалить",
        }.get(name)
        if caption:
            await expect(panel.locator('[data-choice="accept"]')).to_have_text(caption)
        assert not await panel.evaluate("(e) => e.scrollWidth > e.clientWidth + 1")
        if check is not None:
            await check(name)
        key = f"decision-{choice}-{name}-{request.node.name}-{turn}"
        _ = await chat.screenshot(path=folder / f"{key}.png", animations="disabled")
        await panel.locator(f'[data-choice="{choice}"]').click()
        await expect(action).to_have_count(0, timeout=20_000)
        observe(request, "decision", name, key)


@dataclass
class LaraChat:
    page: Page
    seed: SeedMockLLM
    folder: Path
    request: FunctionRequest
    selector: str = LARA_CHAT
    turn: int = 0
    before_accept: Callable[[str], Awaitable[None]] | None = None
    targets: dict[str, dict[str, str | tuple[str, ...]]] = field(default_factory=dict)

    def record_cycle(self, tool: str, changed: str, returned: str, reopened: str) -> None:
        """Attach the verified object views to this test, separately from chat decisions."""
        assert len({changed, returned, reopened}) == 3
        for stage, stem in (("highlight", changed), ("undo", returned), ("reopened", reopened)):
            assert (self.folder / f"{stem}.png").is_file(), (tool, stage, stem)
            observe(self.request, stage, tool, stem)

    async def check_session_file(self, file_id: str, step: str) -> None:
        panel = self.page.locator(self.selector).locator("flow-ui-files-panel")
        trigger = panel.locator("button.trigger")
        await expect(trigger).to_have_attribute("data-remote-change", "", timeout=10_000)
        await trigger.click()
        row = panel.locator(f'button.file-row[data-file-id="{file_id}"]')
        await expect(row).to_have_attribute("data-remote-change", "")
        await expect(row).not_to_have_css("box-shadow", "none")
        await expect(row).to_be_in_viewport()
        await expect(panel.locator(".file-row[data-remote-change]")).to_have_count(1)
        tray = await panel.locator(".tray").bounding_box()
        host = await self.page.locator(self.selector).bounding_box()
        assert tray and host and tray["x"] >= host["x"] - 1
        assert tray["x"] + tray["width"] <= host["x"] + host["width"] + 1
        _ = await self.page.locator(self.selector).screenshot(
            path=self.folder / f"graph-files-{step}.png", animations="disabled",
        )
        await trigger.press("Escape")
        await expect(panel.locator(".tray")).to_have_count(0)

    async def decline(
        self, skills: tuple[str, ...], prompt: str, commands: dict[str, JsonObject], names: list[str],
    ) -> None:
        chat = self.page.locator(self.selector)
        answer = "Действия отклонены."
        await self.seed([
            *load_skills(*skills), *(tool_call(name, **commands[name]) for name in names),
            text_response(answer),
        ])
        await flows_chat_send_message(self.page, prompt, chat_selector=self.selector)
        await decide_tools(self.page, self.selector, names, self.folder, self.request, accept=False,
                           targets=self.targets, turn=self.turn + 1)
        await expect(chat.locator("article.task").last.locator(".bubble.assistant").last).to_contain_text(answer, timeout=20_000)
        await expect(chat.locator(".typing")).to_have_count(0, timeout=20_000)
        turn = chat.locator("article.task").last
        steps = turn.locator(".fu-chip[data-kind=tool][data-status=rejected]")
        await flows_reveal_activity(steps.first, timeout=10_000)
        await expect(steps).to_have_count(len(names))
        task_id = await turn.get_attribute("data-task-id")
        assert task_id
        receipts = await tool_receipts(ui_e2e_company_id(), task_id)
        assert [r.name for r in receipts.values() if r.status == "rejected"] == names
        key = f"decision-declined-{self.request.node.name}-{self.turn}"
        _ = await chat.screenshot(path=self.folder / f"{key}.png", animations="disabled")
        for name in names:
            observe(self.request, "decision", name, key)

    async def __call__(
        self, skills: tuple[str, ...], prompt: str, answer: str,
        nested: tuple[MockLLMQueuedResponse, ...] = (), /, **commands: JsonObject,
    ) -> dict[str, JsonObject]:
        receipts = await self.send(skills, prompt, answer, nested, commands)
        results: dict[str, JsonObject] = {}
        for name, receipt in receipts.items():
            if name in {"reason", "finish"}:
                result: JsonObject = {"text": receipt.result}
            else:
                result = tool_json(receipt.result)
            assert result.get("success") is not False and not result.get("error"), name
            results[name] = result
        return results

    async def send(
        self, skills: tuple[str, ...], prompt: str, answer: str,
        nested: tuple[MockLLMQueuedResponse, ...], commands: dict[str, JsonObject], *, capture: str = "",
    ) -> dict[str, ToolReceipt]:
        reviews = reviewed_names(commands)
        if reviews:
            await self.decline(skills, prompt, commands, reviews)
        self.turn += 1
        stem = f"drawer-{self.request.node.name.removeprefix('test_lara_')}-{self.turn}"
        chat = self.page.locator(self.selector)
        await self.seed([
            *load_skills(*skills), *(tool_call(name, **args) for name, args in commands.items()),
            *nested, text_response(answer),
        ])
        await flows_chat_send_message(self.page, prompt, chat_selector=self.selector)
        await decide_tools(
            self.page, self.selector, reviews, self.folder, self.request,
            accept=True, check=self.before_accept, targets=self.targets, turn=self.turn,
        )
        _ = await flows_chat_wait_reply(chat, answer, timeout=60_000)
        return await check_reply(
            self.page, tuple(commands), answer, self.folder / f"{capture or stem}.png", self.request, selector=self.selector,
        )


@pytest.fixture
async def chat(
    flows_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
    request: pytest.FixtureRequest, tmp_path: Path,
) -> LaraChat:
    await flows_e2e_open_lara_chat(ui_page_system, flows_ui)
    return LaraChat(ui_page_system, mock_llm_redis, tmp_path, request)


@pytest.fixture
async def colleague(frontend_di: FrontendDi, unique_id: str) -> str:
    member = await seed_principal(
        frontend_di, unique_id=f"{unique_id}-reader", company_id=ui_e2e_company_id(), roles=["member"],
    )
    return member.user_id


async def journal_today(page: Page) -> str:
    """Match the journal's calendar day even when the server is still on yesterday in UTC."""
    return cast(str, await page.evaluate("() => new Date().toLocaleDateString('sv-SE')"))


@pytest.fixture
async def open_journal(chat: LaraChat, networkle_ui: AppUI) -> AsyncIterator[Page]:
    page = await chat.page.context.new_page()
    try:
        _ = await page.goto(f"{networkle_ui.origin}/networkle/notes", wait_until="domcontentloaded")
        await expect(page.locator("networkle-daily-notes-page .cards-scroll")).to_have_attribute(
            "aria-busy", "false", timeout=30_000,
        )
        yield page
    finally:
        await page.close()
