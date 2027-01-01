"""Match each visible action to its own persisted result in the current Lara turn."""

from dataclasses import dataclass
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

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


@dataclass
class LaraChat:
    page: Page
    seed: SeedMockLLM
    folder: Path
    request: FunctionRequest
    selector: str = LARA_CHAT
    turn: int = 0

    async def __call__(
        self, skills: tuple[str, ...], prompt: str, answer: str,
        nested: tuple[MockLLMQueuedResponse, ...] = (), /, **commands: JsonObject,
    ) -> dict[str, JsonObject]:
        self.turn += 1
        stem = f"drawer-{self.request.node.name.removeprefix('test_lara_')}-{self.turn}"
        chat = self.page.locator(self.selector)
        await self.seed([
            *load_skills(*skills), *(tool_call(name, **args) for name, args in commands.items()),
            *nested, text_response(answer),
        ])
        await flows_chat_send_message(self.page, prompt, chat_selector=self.selector)
        _ = await flows_chat_wait_reply(chat, answer, timeout=60_000)
        receipts = await check_reply(
            self.page, tuple(commands), answer, self.folder / f"{stem}.png", self.request, selector=self.selector,
        )
        results: dict[str, JsonObject] = {}
        for name, receipt in receipts.items():
            if name in {"reason", "finish"}:
                result: JsonObject = {"text": receipt.result}
            else:
                result = tool_json(receipt.result)
            assert result.get("success") is not False and not result.get("error"), name
            results[name] = result
        return results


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
