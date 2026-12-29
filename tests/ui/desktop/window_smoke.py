"""Настоящее окно после чистой установки. Запускается в CI без авторизации."""

from __future__ import annotations

import asyncio
import sys
import time
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from tests.fixtures.shared_setup import exclusive_slot
from tests.ui.desktop.native import NativeApp, start_native_app
from tests.ui.desktop.sign_in_smoke import check_sign_in

_THEME = """
    const shell = document.querySelector('companion-shell')?.shadowRoot;
    const theme = shell?.querySelector('.themecorner button.theme');
    if (!theme || !shell.querySelector('.center button.cta:enabled') ||
        !shell.querySelector('.center img')?.naturalWidth || document.fonts.status !== 'loaded') return null;
    const box = theme.getBoundingClientRect();
    if (!box.width || !box.height) return null;
    return [theme.title, box.x + box.width / 2, box.y + box.height / 2];
"""


_STATE = """
    const shell = document.querySelector('companion-shell')?.shadowRoot;
    return JSON.stringify({
        shell: !!shell,
        theme: !!shell?.querySelector('.themecorner button.theme'),
        cta: !!shell?.querySelector('.center button.cta'),
        ctaEnabled: !!shell?.querySelector('.center button.cta:enabled'),
        img: shell?.querySelector('.center img')?.naturalWidth ?? null,
        fonts: document.fonts.status,
        url: location.href,
        focus: document.hasFocus(),
    });
"""


async def _theme(app: NativeApp, previous: str | None = None) -> tuple[str, float, float]:
    try:
        return await _theme_wait(app, previous)
    except TimeoutError:
        print(f"THEME-STATE {await app.driver.execute(_STATE)}", file=sys.stderr)
        raise


async def _theme_wait(app: NativeApp, previous: str | None = None) -> tuple[str, float, float]:
    async with asyncio.timeout(30):
        while True:
            result = await app.driver.execute(_THEME)
            if isinstance(result, list) and len(result) == 3:
                title, x, y = result
                assert isinstance(title, str) and title
                assert isinstance(x, (int, float)) and isinstance(y, (int, float))
                if title != previous:
                    return title, x, y
            await asyncio.sleep(0.2)


def _dump_native_log(folder: Path) -> None:
    if sys.platform == "win32":
        import ctypes

        user32 = ctypes.windll.user32
        print(f"SCREEN {user32.GetSystemMetrics(0)}x{user32.GetSystemMetrics(1)}", file=sys.stderr)
    log = folder / "native.log"
    if log.is_file():
        print("NATIVE-LOG-BEGIN", file=sys.stderr)
        print(log.read_text(errors="replace")[-6000:], file=sys.stderr)
        print("NATIVE-LOG-END", file=sys.stderr)


async def check_window(folder: Path, output: Path) -> None:
    async with exclusive_slot("desktop-e2e"):
        try:
            binary = await _check_window(folder, output)
        except BaseException:
            _dump_native_log(folder)
            raise
        # A fresh profile must exercise the same binary as the input check.
        await check_sign_in(folder / "sign-in", binary)


async def _check_window(folder: Path, output: Path) -> Path:
    # Локальный экран до входа. Серверная часть здесь не требуется.
    app = await start_native_app("http://127.0.0.1:9004", folder)
    try:
        shell = await app.driver.find("companion-shell")
        assert await shell.visible()
        await app.focus_window()
        initial, x, y = await _theme(app)
        app.click_content(x, y)
        clicked, _, _ = await _theme(app, initial)
        # Safari не фокусирует кнопку при клике. Отдельно проверяем работу с клавиатуры.
        _ = await app.driver.execute("""
            document.querySelector('companion-shell').shadowRoot
                .querySelector('.themecorner button.theme').focus();
        """)
        app.press_key(" ")
        pressed, _, _ = await _theme(app, clicked)
        assert len({initial, clicked, pressed}) == 3
        # Enter завершает ввод в ячейке. На кнопке тот же ввод замыкает цикл тем.
        app.press_key("\r")
        restored, _, _ = await _theme(app, pressed)
        assert restored == initial
        async with asyncio.timeout(20):
            while True:
                shot = await app.driver.screenshot()
                with Image.open(BytesIO(shot)) as frame:
                    if frame.convert("RGB").getcolors(maxcolors=1) is None:
                        output.parent.mkdir(parents=True, exist_ok=True)
                        _ = output.write_bytes(shot)
                        return app.binary
                await asyncio.sleep(0.25)
    finally:
        await app.close()


def _cleanup_profile(profile: TemporaryDirectory[str]) -> None:
    # WebView2 может держать файлы профиля ещё некоторое время после выхода окна.
    deadline = time.monotonic() + 10
    while True:
        try:
            profile.cleanup()
            return
        except PermissionError as error:
            if sys.platform != "win32" or error.winerror != 32 or time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


if __name__ == "__main__":
    profile = TemporaryDirectory(prefix="linnex-window-")
    try:
        asyncio.run(check_window(Path(profile.name), Path(sys.argv[1])))
    finally:
        _cleanup_profile(profile)
