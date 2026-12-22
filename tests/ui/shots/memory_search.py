"""One real search for the product gallery and the article screenshots."""

from playwright.async_api import Page, expect


async def show_memory_result(page: Page) -> None:
    # The seeded flow uses the same resource id on the canvas and in its agent.
    await page.locator("flow-editor-page").first.evaluate(
        "editor => editor._editor.selectResource({ resourceId: 'memory' })"
    )
    probe = page.locator("flows-agent-memory-resource-editor networkle-memory-probe").first
    await expect(probe).to_be_visible(timeout=30_000)
    await probe.locator("input").fill("Что важно ТехноДару при выборе платформы?")
    await probe.locator(".probe-button").click()
    result = probe.locator(".probe-item").first
    await expect(result).to_be_visible(timeout=30_000)
    await result.evaluate("item => item.scrollIntoView({block: 'center', behavior: 'instant'})")
