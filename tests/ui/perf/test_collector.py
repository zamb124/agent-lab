"""Проверка наблюдателей на независимой странице браузера без сервисных данных."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from playwright.async_api import async_playwright

from tests.ui.perf import report
from tests.ui.perf.collector import UiPerfCollector, public_url


class TestUiPerf(IsolatedAsyncioTestCase):
    def test_public_url(self) -> None:
        self.assertEqual(
            public_url("https://user:secret@example.org:8443/files/a?token=secret#secret"),
            ("https://example.org:8443/files/a", "/files/a"),
        )
        self.assertEqual(public_url("data:text/plain,secret"), ("data:", "/"))

    async def test_webkit_without_input(self) -> None:
        async with async_playwright() as playwright:
            browser = await playwright.webkit.launch()
            try:
                collector = UiPerfCollector("perf-no-input")
                context = await browser.new_context(reduced_motion="no-preference")
                await collector.attach_to_context(context)
                page = await context.new_page()
                snapshot = await collector.snapshot_page(page)
                self.assertFalse(snapshot.observation.reduced_motion)
                self.assertEqual(snapshot.observation.interactions, [])
                self.assertIn("event", snapshot.observation.unavailable)
                if "layout-shift" in snapshot.observation.unavailable:
                    self.assertIsNone(snapshot.observation.layout_shift)
            finally:
                await browser.close()

    async def test_document_observers(self) -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            try:
                collector = UiPerfCollector("perf-interaction")
                context = await browser.new_context(reduced_motion="reduce")
                await collector.attach_to_context(context)
                page = await context.new_page()
                await page.set_content("""
                    <button>Run</button>
                    <script>
                      const button = document.querySelector('button');
                      button.onclick = () => {
                        const until = performance.now() + 80;
                        while (performance.now() < until) { /* deterministic main thread work */ }
                        button.textContent = 'Done';
                      };
                    </script>
                """)
                await page.get_by_role("button").click()
                _ = await page.wait_for_function("window.__uiPerfSnapshot().long_tasks.some(t => t.duration_ms >= 75) && window.__uiPerfSnapshot().observation.interactions.length > 0")
                await collector.capture_context(context)
                await collector.capture_context(context)
                await context.close()
            finally:
                await browser.close()

        result = collector.build_report()
        with TemporaryDirectory() as directory:
            output = Path(directory)
            _ = report.write_test_report(result, root=output)
            _ = report.write_test_report(result, root=output)
            _ = report.rebuild_summary(root=output)
            self.assertEqual(len(list(output.glob("*/*.json"))), 2)
            self.assertIn("reduce", (output / "SUMMARY.md").read_text())

        self.assertEqual(len(result.observations), 1)
        observation = result.observations[0]
        self.assertTrue(observation.reduced_motion)
        self.assertEqual(len(observation.interactions), 1)
        self.assertGreaterEqual(observation.interactions[0].duration_ms, 75)
        self.assertGreater(result.long_task_count, 0)
        self.assertIsNotNone(observation.layout_shift)
