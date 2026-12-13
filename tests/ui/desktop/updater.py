"""Локальный update-сервер и бандл-путь для full-cycle теста updater'а (слой L4).

Production-путь целиком настоящий: подписанный артефакт (`cargo tauri build` с
TAURI_SIGNING_PRIVATE_KEY тестового keypair), minisign-верификация в плагине,
скачивание по HTTP, замена .app на диске, событие `desktop://update-installed`.
Мока нет — контролируется только транспорт раздачи (локальный HTTP-сервер), как
платформа раздаёт latest.json в проде. Endpoint и pubkey вшиты в тестовый бандл
через конфигурацию тестовой сборки. Ключи живут в отдельной временной папке.
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import plistlib
import shutil
import subprocess
import threading
from pathlib import Path
from typing import cast, final, override

REPO_ROOT = Path(__file__).resolve().parents[3]
BUNDLE_DIR = REPO_ROOT / "desktop" / "target" / "debug" / "bundle" / "macos"
APP_BUNDLE_NAME = "Linnex Desktop.app"
ARTIFACT_NAME = "Linnex Desktop.app.tar.gz"
SERVE_ARTIFACT_NAME = "linnex-agent-update.app.tar.gz"
SIGNATURE_NAME = f"{ARTIFACT_NAME}.sig"
UPDATE_SERVER_PORT = 8931
UPDATE_TEST_VERSION = "99.0.0"


@final
class UpdateServer:
    """HTTP-раздача latest.json и артефакта в потоке на фиксированном порту."""

    def __init__(self, directory: Path, port: int = UPDATE_SERVER_PORT) -> None:
        self.downloaded = threading.Event()
        downloaded = self.downloaded

        class Handler(http.server.SimpleHTTPRequestHandler):
            @override
            def do_GET(self) -> None:
                super().do_GET()
                if self.path == f"/{SERVE_ARTIFACT_NAME}":
                    downloaded.set()

        handler = functools.partial(Handler, directory=str(directory))
        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> UpdateServer:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    def pause(self) -> None:
        self._httpd.shutdown()

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{UPDATE_SERVER_PORT}"


def build_test_bundle(key: Path) -> None:
    """Создаём одноразовую подпись только для локального тестового бандла."""
    _ = subprocess.run(  # noqa: S603
        ["npx", "tauri", "signer", "generate", "-w", str(key), "-p", ""],
        check=True,
        cwd=REPO_ROOT,
        stdout=subprocess.DEVNULL,
    )
    public = Path(f"{key}.pub").read_text(encoding="utf-8").strip()
    config = {
        "plugins": {
            "updater": {
                "pubkey": public,
                "endpoints": [f"http://127.0.0.1:{UPDATE_SERVER_PORT}/latest.json"],
                "dangerousInsecureTransportProtocol": True,
            }
        }
    }
    env = {
        **os.environ,
        "TAURI_SIGNING_PRIVATE_KEY": str(key),
        "TAURI_SIGNING_PRIVATE_KEY_PASSWORD": "",
    }
    _ = subprocess.run(  # noqa: S603
        [
            "npx",
            "tauri",
            "build",
            "--debug",
            "--features",
            "e2e",
            "--bundles",
            "app",
            "--config",
            json.dumps(config),
            "--",
            "--locked",
        ],
        check=True,
        cwd=REPO_ROOT / "desktop" / "src-tauri",
        env=env,
    )
    _ = require_updater_bundle()


def installed_version(binary: Path) -> str:
    with (binary.parents[1] / "Info.plist").open("rb") as plist:
        version = cast(object, plistlib.load(plist)["CFBundleShortVersionString"])
        if not isinstance(version, str) or not version:
            raise ValueError("Missing bundle version")
        return version


def require_updater_bundle() -> Path:
    """Бандл с вшитым тестовым endpoint — красная инфраструктурная ошибка, не skip."""
    bundle = BUNDLE_DIR / APP_BUNDLE_NAME
    artifact = BUNDLE_DIR / ARTIFACT_NAME
    signature = BUNDLE_DIR / SIGNATURE_NAME
    missing = [path for path in (bundle, artifact, signature) if not path.exists()]
    if missing:
        raise RuntimeError(f"{missing[0]} отсутствует после сборки")
    return bundle


def compose_update_feed(
    serve_dir: Path,
    *,
    key: Path,
    signature_override: str | None = None,
    version: str = UPDATE_TEST_VERSION,
) -> None:
    """Готовит каталог раздачи: версионно-патченый артефакт + latest.json production-формата.

    Артефакт бандла несёт версию сборки, а anti-tampering tauri-plugin-updater
    требует совпадения с версией ленты — Info.plist патчится, архив перепаковывается
    (COPYFILE_DISABLE=1: AppleDouble-файлы ломают распаковку плагина) и переподписывается
    тестовым ключом. Всё по-настоящему: подпись настоящая, верификация настоящая.
    """
    artifact = _patched_artifact(serve_dir, version, key)
    signature = (
        signature_override
        if signature_override is not None
        else (artifact.parent / f"{artifact.name}.sig").read_text(encoding="utf-8").strip()
    )
    _ = shutil.copy2(artifact, serve_dir / SERVE_ARTIFACT_NAME)
    feed = {
        "version": version,
        "notes": "updater full-cycle e2e",
        "pub_date": "2026-01-01T00:00:00Z",
        "platforms": {
            "darwin-aarch64": {
                "signature": signature,
                "url": f"http://127.0.0.1:{UPDATE_SERVER_PORT}/{SERVE_ARTIFACT_NAME}",
            }
        },
    }
    _ = (serve_dir / "latest.json").write_text(json.dumps(feed, indent=2), encoding="utf-8")


def _patched_artifact(work_dir: Path, version: str, key_path: Path) -> Path:
    """Артефакт с версией ленты: распаковка → патч Info.plist → чистый tar → подпись."""
    _ = require_updater_bundle()
    work = work_dir / "artifact-work"
    work.mkdir(exist_ok=True)
    extraction = work / "extract"
    if extraction.exists():
        shutil.rmtree(extraction)
    extraction.mkdir()
    _ = subprocess.run(  # noqa: S603
        ["tar", "xzf", str(BUNDLE_DIR / ARTIFACT_NAME), "-C", str(extraction)],
        check=True,
        capture_output=True,
    )
    plist = extraction / APP_BUNDLE_NAME / "Contents" / "Info.plist"
    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        _ = subprocess.run(  # noqa: S603
            ["/usr/libexec/PlistBuddy", "-c", f"Set :{key} {version}", str(plist)],
            check=True,
            capture_output=True,
        )
    artifact = work / SERVE_ARTIFACT_NAME
    env = {**os.environ, "COPYFILE_DISABLE": "1"}
    _ = subprocess.run(  # noqa: S603
        ["tar", "czf", str(artifact), APP_BUNDLE_NAME],
        check=True,
        capture_output=True,
        cwd=extraction,
        env=env,
    )
    _ = subprocess.run(  # noqa: S603
        [
            "npx",
            "tauri",
            "signer",
            "sign",
            str(artifact),
            "--private-key-path",
            str(key_path),
            "--password",
            "",
        ],
        check=True,
        capture_output=True,
        text=True,
        cwd=REPO_ROOT / "desktop" / "src-tauri",
    )
    # Signer пишет <артефакт>.sig сам — stdout парсить нельзя: первой строкой там
    # может быть warning ("Signing without an app version..."), а не подпись.
    signature_path = work / f"{SERVE_ARTIFACT_NAME}.sig"
    if not signature_path.exists():
        raise RuntimeError(f"signer не создал {signature_path}")
    return artifact
