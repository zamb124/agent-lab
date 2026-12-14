from __future__ import annotations

import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from scripts.docs import ui_kit_docs
from scripts.docs.prepare import (
    _page_title,
    _populate_scenario_index_tree,
    copy_scenario_images,
)
from scripts.docs.scenario_taxonomy import load_scenario_taxonomy
from scripts.docs.seo_postbuild import _lastmod, _md_mirror, _patch_sitemap
from scripts.gates.repo.scenario_docs_quality import check_readme_quality
from tests.ui.doc_publication import PendingGuide
from tests.ui.scenario_doc import (
    ScenarioRecorder,
    build_screenshot_filename,
    prepare_flat_screenshot_output,
)


class ScenarioScreenshotNamingTest(unittest.TestCase):
    def test_explicit_name_gets_instruction_prefix_and_step_number(self) -> None:
        filename = build_screenshot_filename(
            "send-message-in-channel",
            4,
            "Проверьте сообщение",
            screenshot_name="message-visible-in-channel",
        )

        self.assertEqual(
            filename,
            "send-message-in-channel--04-message-visible-in-channel.png",
        )

    def test_english_label_is_used_as_automatic_fallback(self) -> None:
        filename = build_screenshot_filename(
            "send-message-in-channel",
            1,
            "Откройте нужный канал",
            label_en="Open the target channel",
        )

        self.assertEqual(
            filename,
            "send-message-in-channel--01-open-the-target-channel.png",
        )

    def test_russian_label_is_transliterated_as_automatic_fallback(self) -> None:
        filename = build_screenshot_filename(
            "send-message-in-channel",
            1,
            "Откройте нужный канал",
        )

        self.assertEqual(
            filename,
            "send-message-in-channel--01-otkroyte-nuzhnyy-kanal.png",
        )

    def test_prepare_removes_legacy_and_previous_generated_images_only(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            out_dir = Path(workdir) / "scenario"
            legacy_dir = out_dir / "screenshots"
            legacy_dir.mkdir(parents=True)
            _ = (legacy_dir / "001.png").write_bytes(b"legacy")
            _ = (out_dir / "send-message--01-old.png").write_bytes(b"old")
            preserved = out_dir / "manually-curated.png"
            _ = preserved.write_bytes(b"keep")

            result = prepare_flat_screenshot_output(out_dir, "send-message")

            self.assertEqual(result, out_dir)
            self.assertFalse(legacy_dir.exists())
            self.assertFalse((out_dir / "send-message--01-old.png").exists())
            self.assertTrue(preserved.is_file())


class ScenarioScreenshotLayoutTest(unittest.TestCase):
    def test_ui_kit_stubs_preserve_playwright_steps_in_both_languages(self) -> None:
        with tempfile.TemporaryDirectory() as workspace:
            root = Path(workspace)
            component = "platform-agent-plan"
            source = root / "components" / component
            source.mkdir(parents=True)
            hub = root / "ui-kit"
            entry = {"component": component, "doc_slug": component}
            names = ("README.md", "README.en.md")
            for name in names:
                (source / name).write_text(f"stub {name}", encoding="utf-8")
            with (
                patch.object(ui_kit_docs, "DS_ROOT", root),
                patch.object(ui_kit_docs, "DOCS_HUB", hub),
                patch.object(ui_kit_docs, "_load_catalog", return_value=[entry]),
            ):
                ui_kit_docs._sync_component_readmes()
                for name in names:
                    target = hub / component / name
                    self.assertEqual(target.read_text(encoding="utf-8"), f"stub {name}")
                    target.write_text(f"# {name}\n\n![Step 1](plan.png)", encoding="utf-8")
                ui_kit_docs._sync_component_readmes()
                for name in names:
                    self.assertEqual(
                        (hub / component / name).read_text(encoding="utf-8"),
                        f"# {name}\n\n![Step 1](plan.png)",
                    )

    def test_quality_gate_accepts_flat_named_images(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            scenarios_root = Path(workdir) / "scenarios"
            slug_dir = scenarios_root / "sync" / "chat" / "send-message"
            slug_dir.mkdir(parents=True)
            names = [
                "send-message--01-open-channel.png",
                "send-message--02-message-visible.png",
            ]
            for name in names:
                _ = (slug_dir / name).write_bytes(b"png")
            markdown = (
                "# Как отправить сообщение\n\n"
                "**Для чего:** отправить сообщение в канал.\n\n"
                "**Какие проблемы решает:** видно, что текст попал в ленту.\n\n"
                "**Результат:** сообщение видно в канале.\n\n"
                "## Шаг 1. Откройте канал\n\n"
                f"![Канал]({names[0]})\n\n"
                "## Шаг 2. Найдите поле\n\n"
                "Поле ввода внизу чата.\n\n"
                "## Шаг 3. Введите текст\n\n"
                "Наберите сообщение.\n\n"
                "## Шаг 4. Проверьте сообщение\n\n"
                f"![Сообщение]({names[1]})\n\n"
                "**Демонстрация результата.** Сообщение в ленте.\n\n"
                "**Итог.** Сообщение отправлено.\n"
            )
            _ = (slug_dir / "README.md").write_text(markdown, encoding="utf-8")
            _ = (slug_dir / "README.en.md").write_text(
                "# How to send a message\n\n"
                "## Step 1. Open the channel\n\n"
                f"![Channel]({names[0]})\n\n"
                "## Step 2. Find the field\n\n"
                "The composer is at the bottom.\n\n"
                "## Step 3. Enter the text\n\n"
                "Type the message.\n\n"
                "## Step 4. Verify the message\n\n"
                f"![Message]({names[1]})\n",
                encoding="utf-8",
            )

            errors, warnings = check_readme_quality(scenarios_root)
            self.assertEqual(errors, [])
            self.assertEqual(warnings, [])

    def test_quality_gate_rejects_legacy_subdirectory(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            scenarios_root = Path(workdir) / "scenarios"
            slug_dir = scenarios_root / "sync" / "chat" / "send-message"
            legacy_dir = slug_dir / "screenshots"
            legacy_dir.mkdir(parents=True)
            _ = (legacy_dir / "001.png").write_bytes(b"png")
            markdown = (
                "# Как отправить сообщение\n\n"
                "## Шаг 1. Откройте канал\n\n"
                "![Канал](screenshots/001.png)\n\n"
                "## Шаг 2. Проверьте сообщение\n\n"
                "![Сообщение](screenshots/001.png)\n"
            )
            _ = (slug_dir / "README.md").write_text(markdown, encoding="utf-8")

            errors, _ = check_readme_quality(scenarios_root)

            self.assertTrue(
                any("legacy-каталог screenshots/ запрещён" in error for error in errors)
            )
            self.assertTrue(any("должен лежать рядом с README.md" in error for error in errors))

    def test_docs_prepare_copies_images_next_to_generated_index(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            root = Path(workdir)
            src_dir = root / "source" / "send-message"
            dst_dir = root / "build" / "platform"
            src_dir.mkdir(parents=True)
            dst_dir.mkdir(parents=True)
            image = src_dir / "send-message--01-open-channel.png"
            other = dst_dir / "other-slug--01-keep.png"
            stale = dst_dir / "send-message--99-old.png"
            _ = image.write_bytes(b"png")
            _ = other.write_bytes(b"keep")
            _ = stale.write_bytes(b"old")

            copy_scenario_images(src_dir, dst_dir, slug="send-message")

            self.assertEqual((dst_dir / image.name).read_bytes(), b"png")
            self.assertEqual(other.read_bytes(), b"keep")
            self.assertFalse(stale.exists())
            self.assertFalse((dst_dir / "screenshots").exists())


class ScenarioSidebarNavTest(unittest.TestCase):
    def test_replacing_only_a_screenshot_updates_both_locales(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            root = Path(workdir)
            image = root / "guide--01-screen.png"
            image.touch()
            os.utime(image, (1735689600, 1735689600))
            for name in ("README.md", "README.en.md"):
                page = root / name
                page.write_text(f"![Screen]({image.name})", encoding="utf-8")
                os.utime(page, (1609459200, 1609459200))
                with (
                    patch("scripts.docs.seo_postbuild._original_source", return_value=page),
                    patch("scripts.docs.seo_postbuild._modified_docs", return_value={str(image)}),
                ):
                    self.assertEqual(_lastmod(page), "2025-01-01")

    def test_ui_kit_nav_uses_flat_titled_leaves_in_zensical(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            root = Path(workdir)
            kit = root / "source/platform/ui-kit"
            component = kit / "platform-cron-field"
            component.mkdir(parents=True)
            (kit / "README.md").write_text("# UI Kit\n", encoding="utf-8")
            (component / "README.md").write_text("# Cron Field\n\nBody", encoding="utf-8")
            (root / "index.md").write_text("<!-- services -->", encoding="utf-8")
            guides, section = _populate_scenario_index_tree(
                load_scenario_taxonomy(), root / "source", root / "scenarios", language="ru"
            )
            nav = tomllib.loads(f"nav = [{section}]")["nav"][0]["UI Kit"]
            self.assertEqual(
                nav,
                ["scenarios/platform/ui-kit/index.md", "scenarios/platform/platform-cron-field.md"],
            )
            self.assertNotIn("platform-cron-field", guides)
            self.assertEqual(_page_title(root / nav[1]), "Cron Field")

    def test_sitemap_updates_dates_and_alternates_without_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            path = Path(workdir) / "sitemap.xml"
            base = "https://example.org/documentation"
            url = f"{base}/scenarios/sync/new-guide/"
            path.write_text(
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                f"<url><loc>{url}</loc></url></urlset>",
                encoding="utf-8",
            )
            for stamp in ("2026-01-01", "2026-03-02"):
                _patch_sitemap(path, {url: stamp}, base)
            xml = path.read_text(encoding="utf-8")
            self.assertEqual(xml.count("<lastmod>"), 1)
            self.assertIn("<lastmod>2026-03-02</lastmod>", xml)
            self.assertEqual(xml.count('rel="alternate"'), 2)
            self.assertIn("/documentation/en/scenarios/sync/new-guide/", xml)
            with self.assertRaises(ValueError):
                _patch_sitemap(path, {}, base)


class ScenarioPublicationTest(unittest.IsolatedAsyncioTestCase):
    @patch.dict("os.environ", UI_SCENARIO_DOCS="1")
    @patch("tests.ui.scenario_doc.await_screenshot_ready", new_callable=AsyncMock)
    async def test_incomplete_run_preserves_previous_guide(self, _ready: AsyncMock) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            root = Path(workdir)
            dest = root / "published"
            dest.mkdir()
            previous_image = dest / "lesson--01-old.png"
            previous_image.write_bytes(b"old")
            (dest / "README.md").write_text("old", encoding="utf-8")
            recorder = ScenarioRecorder(
                title="Урок", title_en="Lesson", description="Описание", description_en="Description",
                service="sync", tag="chat", slug="lesson", out_dir=root / "stage",
            )
            pending = PendingGuide(recorder, dest)
            page = AsyncMock()
            page.screenshot.side_effect = lambda **kwargs: Path(kwargs["path"]).write_bytes(b"new")
            for i in range(2):
                await recorder.step(f"Шаг {i}", page, label_en=f"Action {i}")
            pending.publish()
            self.assertEqual(previous_image.read_bytes(), b"old")
            self.assertEqual((dest / "README.md").read_text(encoding="utf-8"), "old")
            self.assertFalse((dest / "README.en.md").exists())
            pending.passed = True
            pending.publish()
            self.assertFalse(previous_image.exists())
            self.assertEqual(len(list(dest.glob("*.png"))), 2)
            for name in ("README.md", "README.en.md"):
                for image in dest.glob("*.png"):
                    self.assertIn(image.name, (dest / name).read_text(encoding="utf-8"))

    @patch.dict("os.environ", UI_SCENARIO_DOCS="1")
    async def test_recorder_adds_unlisted_lesson_to_both_locales(self) -> None:
        with tempfile.TemporaryDirectory() as workdir:
            root = Path(workdir)
            recorder = ScenarioRecorder(
                title="Новый урок",
                title_en="New lesson",
                description="**Для чего:** Найти канал.",
                description_en="**What for:** Find a channel.",
                service="sync",
                tag="chat",
                slug="new-guide",
                out_dir=root / "source/sync/chat/new-guide",
            )
            for i in range(4):
                await recorder.step(f"Действие {i}", label_en=f"Action {i}")
            recorder.finalize()
            for lang, title, purpose in (
                ("ru", "Новый урок", "Найти канал."),
                ("en", "New lesson", "Find a channel."),
            ):
                dest = root / lang
                dest.mkdir()
                (dest / "index.md").write_text("<!-- services -->", encoding="utf-8")
                menu = _populate_scenario_index_tree(
                    load_scenario_taxonomy(), root / "source", dest / "scenarios", language=lang
                )
                self.assertIn("scenarios/sync/new-guide.md", menu[0])
                service = dest / "scenarios/sync"
                lesson = service / "new-guide.md"
                self.assertEqual(_page_title(lesson), title)
                self.assertIn(f'description: "{purpose}"', lesson.read_text(encoding="utf-8"))
                self.assertIn(
                    'href="new-guide/"', (service / "index.md").read_text(encoding="utf-8")
                )
                self.assertIn(
                    'href="scenarios/sync/"', (dest / "index.md").read_text(encoding="utf-8")
                )
                with lesson.open("a", encoding="utf-8") as source:
                    source.write("![Step](new-guide--01-shot.png)")
                mirror = service / "new-guide"
                mirror.mkdir()
                _md_mirror(mirror / "index.html", lesson)
                self.assertIn(
                    "](../new-guide--01-shot.png)",
                    (mirror / "index.md").read_text(encoding="utf-8"),
                )


if __name__ == "__main__":
    _ = unittest.main()
