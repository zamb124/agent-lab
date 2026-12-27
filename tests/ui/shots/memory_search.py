"""Memory graph and search for the product gallery and the article screenshots."""

from playwright.async_api import Page, expect

from tests.ui.shots.seed_content import api_origin


async def open_memory_graph(page: Page, seeded: dict[str, object], *, depth: int, cover: bool = False) -> None:
    root_id = str(seeded["memory_root_entity_id"])
    assert root_id, "memory root entity not seeded"
    await page.goto(
        f"{api_origin('networkle')}/networkle/graph?view=3d&root={root_id}&depth={depth}",
        wait_until="domcontentloaded",
    )
    await page.locator("networkle-sidebar").get_by_text(str(seeded["memory_namespace"]), exact=False).first.click()
    canvas = page.locator("networkle-graph-workspace networkle-graph-canvas")
    await expect(canvas).to_be_visible()
    # The engine clears _autoFitPending after its 120 layout ticks. Wait for
    # the seeded graph, then the actual camera transition, even on slow GPUs.
    await canvas.evaluate(
        """async (el, rootId) => {
            const deadline = performance.now() + 30000;
            while (performance.now() < deadline) {
                const nodes = el._graphInstance?.graphData()?.nodes;
                if (nodes?.length > 1 && nodes.some(node => node.id === rootId) && !el._autoFitPending) {
                    await document.fonts.ready;
                    return;
                }
                await new Promise(requestAnimationFrame);
            }
            throw new Error('Memory graph did not finish laying out the seeded entities');
        }""",
        root_id,
    )
    # graph-canvas auto-fit lasts 300 ms, the cover uses a tighter 400 ms fit.
    if cover:
        await canvas.evaluate("(el) => { el._graphInstance.zoomToFit(400, 30); }")
    await page.wait_for_timeout(400 if cover else 300)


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
