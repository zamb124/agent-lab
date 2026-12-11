"""Evidence-pack desktop E2E: артефакты прогона в `reports/desktop/<nodeid>/`.

Каждый прогон оставляет осматриваемое доказательство: финальный кадр окна (final.png
или failure.png), кадры A2A-проба, JSONL-трафик ядра, консоль браузера. Упавший тест
обязан объяснять себя без живого воспроизведения.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from core.types import JsonValue

REPO_ROOT = Path(__file__).resolve().parents[3]
REPORTS_ROOT = REPO_ROOT / "reports" / "desktop"

_NODEID_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def evidence_dir(nodeid: str) -> Path:
    """Каталог артефактов теста: `reports/desktop/<file>::<test>/` безопасными именами."""
    return REPORTS_ROOT / _NODEID_SAFE.sub("_", nodeid)


class EvidencePack:
    """Пишет артефакты одного теста; `finish` оставляет их только при падении."""

    def __init__(self, nodeid: str) -> None:
        self.dir: Path = evidence_dir(nodeid)
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        return self.dir / name

    def append_jsonl(self, name: str, entry: JsonValue) -> None:
        with (self.dir / name).open("a", encoding="utf-8") as stream:
            _ = stream.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def write_text(self, name: str, text: str) -> None:
        _ = (self.dir / name).write_text(text, encoding="utf-8")

    def write_json(self, name: str, value: JsonValue) -> None:
        _ = (self.dir / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def finish(self, *, failed: bool) -> None:
        if failed:
            self.write_text(
                "README.txt",
                "Артефакты упавшего desktop E2E: console.log, a2a-probe.json, "
                + "core-driver.jsonl, failure.png.\n",
            )


class CoreTrafficLogger:
    """JSONL-журнал строк core_stdio: каждый запрос, ответ и интеракция ядра."""

    def __init__(self, pack: EvidencePack) -> None:
        self._pack: EvidencePack = pack

    def log(self, direction: str, payload: JsonValue) -> None:
        self._pack.append_jsonl(
            "core-driver.jsonl",
            {"at": round(time.monotonic(), 3), "direction": direction, "payload": payload},
        )
