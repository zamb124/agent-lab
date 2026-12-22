"""Проверка наблюдателей на независимой странице браузера без сервисных данных."""

from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fixtures.chromium import Browsers
from tests.ui.perf import report
from tests.ui.perf.collector import UiPerfCollector, public_url


class TestUiPerf:
    def test_public_url(self) -> None:
        assert public_url("https://user:secret@example.org:8443/files/a?token=secret#secret") == (
            "https://example.org:8443/files/a", "/files/a",
        )
        assert public_url("data:text/plain,secret") == ("data:", "/")

    async def test_webkit_without_input(self, browsers: Browsers) -> None:
        browser = await browsers.get("webkit")
        collector = UiPerfCollector("perf-no-input")
        async with await browser.new_context(reduced_motion="no-preference") as context:
            await collector.attach_to_context(context)
            page = await context.new_page()
            snapshot = await collector.snapshot_page(page)
            assert not snapshot.observation.reduced_motion
            assert snapshot.observation.interactions == []
            assert "event" in snapshot.observation.unavailable
            if "layout-shift" in snapshot.observation.unavailable:
                assert snapshot.observation.layout_shift is None

    async def test_document_observers(self, browsers: Browsers) -> None:
        browser = await browsers.get("chromium")
        collector = UiPerfCollector("perf-interaction")
        async with await browser.new_context(reduced_motion="reduce") as context:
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

        result = collector.build_report()
        with TemporaryDirectory() as directory:
            output = Path(directory)
            _ = report.write_test_report(result, root=output)
            _ = report.write_test_report(result, root=output)
            _ = report.rebuild_summary(root=output)
            assert len(list(output.glob("*/*.json"))) == 2
            assert "reduce" in (output / "SUMMARY.md").read_text()

        assert len(result.observations) == 1
        observation = result.observations[0]
        assert observation.reduced_motion
        assert len(observation.interactions) == 1
        assert observation.interactions[0].duration_ms >= 75
        assert result.long_task_count > 0
        assert observation.layout_shift is not None
