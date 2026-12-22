"""Публикация инструкции только после успешного теста и завершения его фикстур."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder
from tests.ui.scenario_doc import ScenarioRecorder


@dataclass
class PendingGuide:
    recorder: ScenarioRecorder | ComponentDocRecorder
    destination: Path
    passed: bool = False

    def publish(self) -> None:
        if not self.passed or self.recorder.disabled():
            return
        self.recorder.finalize()
        stage = self.recorder.out_dir
        pages = [stage / "README.md", stage / "README.en.md"]
        images = [stage / step.image_rel for step in self.recorder.steps if step.image_rel]
        if not images or not all(path.is_file() for path in [*pages, *images]):
            raise ValueError(f"Неполная инструкция {self.recorder.slug}: нужны обе локали и скриншоты")
        self.destination.mkdir(parents=True, exist_ok=True)
        stale = set(self.destination.glob(f"{self.recorder.slug}--*.png"))
        for path in [*images, *pages]:
            target = self.destination / path.name
            stale.discard(target)
            shutil.move(str(path), target)
        for path in stale:
            path.unlink()
        legacy = self.destination / "screenshots"
        if legacy.is_dir():
            shutil.rmtree(legacy)


PENDING_GUIDE = pytest.StashKey[PendingGuide]()


def stage_guide(
    item: pytest.Item, tmp_path: Path, recorder: ScenarioRecorder | ComponentDocRecorder
) -> None:
    destination = recorder.out_dir
    if "TEST_RUN_DIR" in os.environ and os.environ.get("PUBLISH_UI_GUIDES") != "1":
        destination = Path(os.environ["TEST_RUN_DIR"]) / "guides" / destination.resolve().relative_to(item.config.rootpath)
    item.stash[PENDING_GUIDE] = PendingGuide(recorder, destination)
    recorder.out_dir = tmp_path / "scenario-doc" / recorder.slug
