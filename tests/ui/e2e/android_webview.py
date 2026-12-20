"""Only the debug WebView of the explicitly launched Android emulator process."""

from __future__ import annotations

import asyncio
import base64
import os
import re
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree import ElementTree

from aiohttp import ClientSession, ClientWebSocketResponse, WSMessageTypeError
from PIL import Image, ImageChops

from core.push.message import PushMessage
from core.types import JsonObject, parse_json_array, parse_json_object, require_json_object
from mobile.scripts.check_preview import PreviewMode, cached_png, damage_preview, preview_link
from tests.ui.e2e.native_device import execute, launch_timings


class AndroidView:
    def __init__(self, connection: ClientWebSocketResponse, client: ClientSession):
        self.connection: ClientWebSocketResponse = connection
        self.client: ClientSession = client
        self.sequence: int = 0

    async def close(self) -> None:
        try:
            _ = await self.connection.close()
        finally:
            await self.client.close()

    async def evaluate(self, expression: str, *, await_promise: bool = False, timeout: int = 15) -> object:
        self.sequence += 1
        await self.connection.send_json({"method": "Runtime.evaluate", "id": self.sequence,
                                         "params": {"expression": expression, "returnByValue": True, "userGesture": True, "awaitPromise": await_promise}})
        async with asyncio.timeout(timeout):
            while True:
                try:
                    message = parse_json_object(await self.connection.receive_str())
                except WSMessageTypeError as exc:
                    if self.connection.closed:
                        raise ConnectionError("WebView target closed") from exc
                    raise
                if message.get("id") != self.sequence:
                    continue
                result = require_json_object(message["result"])
                if "exceptionDetails" in result:
                    raise RuntimeError("Android WebView evaluation failed")
                return require_json_object(result["result"]).get("value")


class AndroidDevice:
    def __init__(self, serial: str, bundle: str, *origins: str):
        if not re.fullmatch(r"emulator-\d+", serial):
            raise ValueError("A disposable emulator is required")
        self.origins: tuple[str, ...] = tuple(origin + "/" for origin in origins)
        self.serial: str = serial
        self.bundle: str = bundle
        self.port: str = ""
        self.foreground_pid: str = ""
        self._launched: set[str] = set()
        self._running: str = ""
        self._timings: dict[str, int] = {}

    async def adb(self, *args: str) -> str:
        return await execute("adb", "-s", self.serial, *args)

    async def require_disposable(self) -> None:
        directory = Path(os.environ["LINNEX_SIM_DIR"])
        if (not (directory / "avd/LinnexQA.avd").is_dir()
                or self.serial != (directory / "udid").read_text().strip()
                or (await self.adb("emu", "avd", "name")).splitlines()[:1] != ["LinnexQA"]):
            raise ValueError("Expected the disposable LinnexQA emulator for this run")

    async def _window(self) -> ElementTree.Element:
        path = "/data/local/tmp/window.xml"
        # A transitioning window has no idle accessibility tree. Never read a prior dump.
        async with asyncio.timeout(30):
            while True:
                data = await self.adb("shell", f"rm -f {path}; uiautomator dump {path} >/dev/null; if test -s {path}; then cat {path}; fi")
                if data:
                    return ElementTree.fromstring(data)
                await asyncio.sleep(.25)

    async def allow_notifications(self) -> None:
        async with asyncio.timeout(30):
            while True:
                tree = await self._window()
                for node in tree.iter("node"):
                    if node.get("resource-id", "").endswith("permissioncontroller:id/permission_allow_button"):
                        await self._tap(node)
                        return
                await asyncio.sleep(.2)

    async def stop_for_push(self) -> None:
        # A force-stopped package cannot receive FCM. Kill only the background process.
        _ = await self.adb("shell", "input", "keyevent", "HOME")
        async with asyncio.timeout(30):
            while await self.adb("shell", "pidof", "-s", self.bundle, "||", "true"):
                _ = await self.adb("shell", "am", "kill", self.bundle)
                await asyncio.sleep(.5)
        _ = await self.adb("forward", "--remove", "tcp:" + self.port)
        self.port = self._running = ""

    async def _records(self, event: str) -> list[str]:
        fields = "NotificationRecord[(]|android[.](chronometerCountDown|showChronometer|picture=|title=|text=)|PendingIntentRecord|linnex[.](tracking|version)"
        # An empty notification list is valid during polling. A timed-out dump is not evidence of removal.
        listing = await self.adb("shell", f"dumpsys -t 30 notification --noredact | grep -E 'Notification Manager state|DUMP TIMEOUT|{fields}'")
        if "Notification Manager state" not in listing or "DUMP TIMEOUT" in listing:
            raise RuntimeError("Incomplete notification service dump")
        return [record for record in listing.split("NotificationRecord(")[1:]
                if f"pkg={self.bundle} " in record.splitlines()[0] and f"tag={event} " in record.splitlines()[0]]

    async def verify_timer_replay(self, stale: PushMessage, fresh: PushMessage,
                                  send: Callable[[PushMessage], Awaitable[None]]) -> None:
        """A missing banner alone cannot prove delivery. Require a newer packet on this installation."""
        await self.require_disposable()
        assert stale.timer_thread() and stale.timer_thread() == fresh.timer_thread()
        assert stale.event_id != fresh.event_id and stale.timer_version() < fresh.timer_version()
        await send(stale)
        for _ in range(4):
            await asyncio.sleep(.5)
            assert not await self._records(stale.event_id)
        await send(fresh)
        async with asyncio.timeout(40):
            while not await self._records(fresh.event_id):
                assert not await self._records(stale.event_id)
                await asyncio.sleep(.5)
        await asyncio.sleep(1)
        record, = await self._records(fresh.event_id)
        assert f"linnex.version=Long ({fresh.timer_version()})" in record
        assert "android.chronometerCountDown=Boolean (true)" in record
        assert not await self._records(stale.event_id)
        print(self.bundle, "· FCM принял повтор, старый баннер отсутствует, новая версия показана")

    @asynccontextmanager
    async def _network(self, mode: PreviewMode | None) -> AsyncGenerator[None]:
        if mode is None:
            yield
            return
        settings = ("shell", "settings")
        assert await self.adb(*settings, "get", "global", "http_proxy") == "null"
        async with preview_link(mode) as port:
            # The emulator routes 10.0.2.2 to host loopback. A per-request adb
            # reverse can race a late connection when the mapping is removed.
            try:
                _ = await self.adb(*settings, "put", "global", "http_proxy", f"10.0.2.2:{port}")
                await asyncio.sleep(1)
                yield
            finally:
                _ = await self.adb(*settings, "put", "global", "http_proxy", ":0")
                _ = await self.adb(*settings, "delete", "global", "http_proxy")

    async def _expand_notifications(self, screenshot: Path) -> None:
        # A tap that launches an activity collapses the shade asynchronously.
        # Wait for a focused window and pull down once the animation has ended.
        try:
            async with asyncio.timeout(40):
                while True:
                    focus = await self.adb("shell", "dumpsys window | grep mCurrentFocus")
                    if "NotificationShade" in focus:
                        return
                    if "Window{" in focus:
                        _ = await self.adb("shell", "input", "swipe", "350", "1", "350", "1150", "350")
                    await asyncio.sleep(.8)
        except TimeoutError:
            await self.screenshot(screenshot.with_suffix(".shade.png"))
            raise

    async def _timer_button(self, screenshot: Path, *, stop: bool, combined: bool) -> tuple[int, int]:
        # NotificationShade can have focus before SystemUI paints the action. Only tap
        # once the caption in the expected column has reached its full size.
        column = 110 if stop else (405 if combined else 215)
        async with asyncio.timeout(30):
            while True:
                await self.screenshot(screenshot)
                with Image.open(screenshot) as image:
                    # The action row is lower when BigPictureStyle is expanded. Scan
                    # contiguous text rows from below, ignoring the illustration.
                    area = image.crop((column, 510, column + 140, 1130))
                    blue = ImageChops.subtract(area.getchannel("B"), area.getchannel("R"))
                    mask = blue.point([0] * 41 + [255] * 215)
                    rows = mask.getprojection()[1]
                    bottom = len(rows)
                    for y in range(len(rows) - 1, -1, -1):
                        if rows[y]:
                            continue
                        if 8 < bottom - y - 1 < 32:
                            bounds = mask.crop((0, y + 1, mask.width, bottom)).getbbox()
                            if bounds and bounds[2] - bounds[0] > 45:
                                return column + (bounds[0] + bounds[2]) // 2, 510 + (y + 1 + bottom) // 2
                        bottom = y
                await asyncio.sleep(.3)

    async def verify_timer(
        self, event: str, screenshot: Path, *, remote: Callable[[bool], Awaitable[tuple[str, int]]] | None = None,
        on_open: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        # A running chronometer prevents uiautomator dump from reaching its one-second
        # idle window. Restrict coordinate taps to the dedicated API 35 test image.
        assert await self.adb("shell", "wm", "size") == "Physical size: 720x1600"
        assert await self.adb("shell", "getprop", "ro.build.version.sdk") == "35"

        async def check_foreground() -> None:
            assert on_open is not None
            async with asyncio.timeout(20):
                while self.bundle not in await self.adb("shell", "dumpsys window | grep mCurrentFocus"):
                    await asyncio.sleep(.3)
            await on_open()
            _ = await self.adb("shell", "input", "keyevent", "HOME")
            async with asyncio.timeout(20):
                while "launcher" not in (await self.adb("shell", "dumpsys window | grep mCurrentFocus")).lower():
                    await asyncio.sleep(.3)

        try:
            for stop in (False, True):
                if stop:
                    await self._expand_notifications(screenshot)
                    await asyncio.sleep(.7)
                record, = await self._records(event)
                assert "android.picture=Bitmap (96x96)" in record
                if stop:
                    assert re.search(r'^[ ]+\[0\] "(Stop timer|Остановить таймер)" -> PendingIntent', record, re.MULTILINE)
                    screenshot = screenshot.with_suffix(".timer.png")
                x, y = await self._timer_button(screenshot, stop=stop, combined=on_open is not None)
                if stop and remote:
                    update_id, version = await remote(False)
                    async with asyncio.timeout(40):
                        while True:
                            # While replacing a notification, dumpsys can include both the posted
                            # and the enqueued record. Require exactly one stable, updated record.
                            records = await self._records(event)
                            if len(records) == 1 and f"linnex.version=Long ({version})" in records[0]:
                                await asyncio.sleep(.5)
                                record, = await self._records(event)
                                assert f"linnex.version=Long ({version})" in record
                                break
                            await asyncio.sleep(.4)
                    assert "linnex.tracking=Boolean (true)" in record
                    assert "android.chronometerCountDown=Boolean (true)" in record
                    assert "Встреча перенесена" in record and "Скоро встреча Sync" not in record
                    assert not await self._records(update_id)
                    await self.screenshot(screenshot.with_suffix(".updated.png"))
                    if on_open:
                        # Open the rescheduled notification. Its event ID changed,
                        # but the same timer must remain pinned until remote end.
                        _ = await self.adb("shell", "input", "tap", "315", str(y - 78))
                        await check_foreground()
                        record, = await self._records(event)
                        assert "linnex.tracking=Boolean (true)" in record and f"linnex.version=Long ({version})" in record
                        assert not await self._records(update_id)
                    end_id, _ = await remote(True)
                    async with asyncio.timeout(40):
                        while await self._records(event):
                            await asyncio.sleep(.4)
                    assert not await self._records(end_id)
                    return
                _ = await self.adb("shell", "input", "tap", str(x), str(y))
                if on_open and not stop:
                    await check_foreground()
                async with asyncio.timeout(30):
                    while True:
                        records = await self._records(event)
                        if stop and not records:
                            return
                        if not stop and records and "linnex.tracking=Boolean (true)" in records[0]:
                            record, = records
                            assert "android.chronometerCountDown=Boolean (true)" in record
                            break
                        await asyncio.sleep(.2)
        finally:
            _ = await self.adb("shell", "cmd", "statusbar", "collapse")

    @asynccontextmanager
    async def _preview_banner(self, event: str, mode: PreviewMode | None, title: str, body: str) -> AsyncGenerator[None]:
        await self.require_disposable()
        assert re.fullmatch("[0-9a-f]{32}", event)
        _ = await self.adb("shell", "input", "keyevent", "HOME")
        async with self._network(mode):
            yield
            await self._assert_preview(event, mode, title, body)

    async def calendar_banner(self, screenshot: Path, send: Callable[[], Awaitable[PushMessage]]) -> PushMessage:
        await self.require_disposable()
        _ = await self.adb("shell", "input", "keyevent", "HOME")
        async with self._network("interrupt"):
            message = await send()
            await self._assert_preview(message.event_id, "interrupt", message.title, message.message)
        await self._expand_notifications(screenshot)
        return message

    async def _assert_preview(self, event: str, mode: PreviewMode | None, title: str, body: str) -> None:
        async with asyncio.timeout(65):
            while not (matches := await self._records(event)):
                await asyncio.sleep(.25)
        record, = matches
        assert title and body and title in record and body in record
        assert "android.chronometerCountDown=Boolean (true)" in record
        assert "android.showChronometer=Boolean (true)" in record
        expected = "96x96" if mode in ("interrupt", "slow") else "192x192"
        pictures = re.findall(r"android[.]picture=Bitmap [(]([0-9]+x[0-9]+)[)]", record)
        assert pictures == [expected], (self.bundle, mode, expected, pictures)
        assert re.search(r'^[ ]+\[0\] "(Open|Открыть)" -> PendingIntent', record, re.MULTILINE)
        assert re.search(r'^[ ]+\[1\] "(Start timer|Запустить таймер)" -> PendingIntent', record, re.MULTILINE)
        assert re.search(r'^[ ]+\[2\] "(Open with timer|Открыть с таймером)" -> PendingIntent', record, re.MULTILINE)

    async def verify_preview_recovery(self, send: Callable[[str], Awaitable[None]], *, title: str, body: str) -> None:
        """Slow link, fresh load, process death, disk hit, damaged file, and recovery."""
        previous = ""
        path = "cache/push-preview"
        command = ("shell", "run-as", self.bundle)
        modes: tuple[PreviewMode, ...] = ("slow", "full", "cached", "interrupt", "full", "interrupt", "full")
        original = self._running
        saved = b""
        damaged = b""

        async def entry() -> bytes:
            return base64.b64decode(await self.adb(*command, "base64", path))

        for mode in modes:
            if mode == "cached":
                await self._require_running(original)
                await self.verify_responsive(original)
                await self.stop_for_push()
            elif mode == "interrupt":
                # Only the disposable debug installation verified by _preview_banner.
                if not damaged:
                    offset, damaged = damage_preview(saved)
                    write = f"dd of={path} bs=1 seek={offset} count=1 conv=notrunc"
                    _ = await self.adb("shell", f"printf '\\{damaged[offset]:03o}' | run-as {self.bundle} {write}")
                    print(self.bundle, "changed one bit at offset", offset, "of", len(saved))
                else:
                    _ = await self.adb(*command, "truncate", "-s", "4", path)
                    damaged = saved[:4]
                assert await entry() == damaged
            event = uuid4().hex
            async with self._preview_banner(event, mode, title, body):
                await send(event)
            if mode == "cached":
                pid = await self.adb("shell", "pidof", "-s", self.bundle)
                assert pid.isdecimal() and pid != original
                self._running = pid
            await self._require_running(self._running)
            if mode == "slow":
                assert "push-preview" not in (await self.adb(*command, "ls", "-a", "cache")).splitlines()
                size = 0
            elif mode == "interrupt":
                assert await entry() == damaged
                size = len(damaged)
            else:
                # The notification can be visible before the atomic write finishes.
                async with asyncio.timeout(10):
                    while True:
                        files = (await self.adb(*command, "ls", "-a", "cache")).splitlines()
                        if "push-preview" in files and "push-preview.new" not in files:
                            current = await entry()
                            if current != damaged:
                                break
                        await asyncio.sleep(.2)
                if mode == "cached":
                    assert current == saved
                if saved:
                    assert cached_png(current) == cached_png(saved)
                saved = current
                size = len(current)
            if previous:
                assert not await self._records(previous)
            previous = event
            print(self.bundle, mode, size, "cache bytes")
        await self.verify_responsive(self._running)

    @asynccontextmanager
    async def rich_banner(self, screenshot: Path, event: str, *, slow: bool, timer: bool, title: str, body: str) -> AsyncGenerator[None]:
        mode: PreviewMode | None = None
        if slow:
            mode = "interrupt" if os.environ.get("LINNEX_SIM_INTERRUPT") == "1" else "slow"
        async with self._preview_banner(event, mode, title, body):
            yield
        await self._expand_notifications(screenshot)
        if timer:
            return
        await self.screenshot(screenshot)
        _ = await self.adb("shell", "cmd", "statusbar", "collapse")
        await self._activate()
        await self._require_running(self._running)

    @asynccontextmanager
    async def banner(
        self, screenshot: Path, on_tap: Callable[[], None] | None = None,
        on_foreground: Callable[[], None] | None = None, *, tap: bool = True,
        before_tap: Callable[[], Awaitable[None]] | None = None, action: bool = False,
    ) -> AsyncGenerator[None]:
        _ = await self.adb("shell", "input", "keyevent", "HOME")
        yield
        async with asyncio.timeout(65):
            while True:
                _ = await self.adb("shell", "cmd", "statusbar", "expand-notifications")
                tree = await self._window()
                titles = [n for n in tree.iter("node") if n.get("package") == "com.android.systemui"
                          and n.get("text") == "Задача выполнена"]
                if titles:
                    break
                await asyncio.sleep(.5)
        target, = titles
        if action:
            target, = [node for node in tree.iter("node") if node.get("package") == "com.android.systemui"
                       and node.get("text") in ("Open", "Открыть") and node.get("clickable") == "true"]
        assert any(n.get("text") == "Открыть диалог" for n in tree.iter("node"))
        await self.screenshot(screenshot)
        if tap:
            if before_tap:
                await before_tap()
            if on_tap:
                on_tap()
            await self._tap(target)
        else:
            _ = await self.adb("shell", "cmd", "statusbar", "collapse")
            await self._activate()
        async with asyncio.timeout(30):
            while True:
                resumed = await self.adb("shell", "dumpsys", "activity", "activities")
                if any(self.bundle + "/" in line and "ResumedActivity" in line for line in resumed.splitlines()):
                    break
                await asyncio.sleep(.2)
        if on_foreground:
            on_foreground()
        self.foreground_pid = await self.adb("shell", "pidof", "-s", self.bundle)
        if not self.port:
            self._running = self.foreground_pid
            self.port = await self.adb("forward", "tcp:0", "localabstract:webview_devtools_remote_" + self._running)
        await self._require_running(self._running)

    async def _require_running(self, pid: str) -> None:
        if await self.adb("shell", "pidof", "-s", self.bundle, "||", "true") != pid:
            raise RuntimeError("Android process exited or was replaced")

    async def _activate(self) -> None:
        _ = await self.adb("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN", "-c",
                           "android.intent.category.LAUNCHER", "-n", self.bundle + "/io.linnex.app.MainActivity")

    async def launch_shell(self) -> str:
        await self._activate()
        pid = await self.adb("shell", "pidof", "-s", self.bundle)
        assert pid.isdecimal() and pid not in self._launched
        self._launched.add(pid)
        self._running = self.foreground_pid = pid
        self.port = await self.adb("forward", "tcp:0", "localabstract:webview_devtools_remote_" + pid)
        return pid

    async def launch(self) -> str:
        pid = await self.launch_shell()
        # LaunchPanel.ready reports this after hiding the overlay and calling
        # reportFullyDrawn. An HTML progress indicator can outlive that panel.
        # Only the newly launched process may signal readiness.
        # Read buffered events and follow this PID in a single subscription.
        # Spawning pidof and dumping logcat repeatedly competes with WebView on startup.
        async with asyncio.timeout(75):
            log = await self.adb("logcat", "-b", "main", "--pid=" + pid, "-v", "raw",
                                 "--regex=first_route_ms=", "--max-count=1", "Linnex:I", "*:S")
            await self._require_running(pid)
            self._timings = launch_timings(log)
        return pid

    async def launch_timings(self, pid: str) -> dict[str, int]:
        assert pid == self._running
        await self._require_running(pid)
        await self.verify_responsive(pid)
        return self._timings

    async def verify_responsive(self, pid: str) -> None:
        # ActivityManager emits both records from system_server. The app PID
        # is in the event payload, so a logcat --pid filter would hide ANRs.
        assert pid.isdecimal()
        events = await self.adb("logcat", "-d", "-b", "events", "-v", "raw",
                                "am_proc_start:I", "am_anr:I", "*:S")
        process = rf"^\[\d+,{pid},"
        package = re.escape(self.bundle) + ","
        assert re.search(process + r"\d+," + package, events, re.MULTILINE), "Missing Android process start"
        assert not re.search(process + package, events, re.MULTILINE), f"Android ANR during launch of {self.bundle}"

    async def _retry(self, title: str | None = None) -> ElementTree.Element | None:
        tree = await self._window()
        if title and not any(n.get("package") == self.bundle and n.get("text") == title for n in tree.iter("node")):
            return None
        buttons = [node for node in tree.iter("node") if node.get("package") == self.bundle
                   and node.get("text") == "Повторить" and node.get("class") == "android.widget.Button"
                   and node.get("enabled") == node.get("clickable") == "true"]
        assert len(buttons) <= 1
        return buttons[0] if buttons else None

    async def retry_visible(self, *, title: str | None = None) -> bool:
        return await self._retry(title) is not None

    async def _tap(self, node: ElementTree.Element) -> None:
        x, y, right, bottom = map(int, re.findall(r"\d+", node.attrib["bounds"]))
        _ = await self.adb("shell", "input", "tap", str((x + right) // 2), str((y + bottom) // 2))

    async def press_retry(self) -> None:
        button = await self._retry()
        assert button is not None
        await self._tap(button)

    async def terminate(self) -> None:
        _ = await self.adb("shell", "am", "force-stop", self.bundle)
        if self.port:
            _ = await self.adb("forward", "--remove", "tcp:" + self.port)
            self.port = ""

        # Android keeps a bounded exit history. Check each PID before the next launch.
        if not self._running:
            return
        pattern = rf"\bpid=(\d+)[^\n]*\n\s*process={re.escape(self.bundle)} (reason=[^\n]+)"
        async with asyncio.timeout(10):
            while True:
                report = await self.adb("shell", "dumpsys", "activity", "exit-info", self.bundle)
                exits = {event.group(1): event.group(2) for event in re.finditer(pattern, report)}
                if self._running in exits:
                    break
                await asyncio.sleep(.25)
        reason = exits[self._running]
        assert "(FORCE STOP)" in reason and "status=0" in reason, (self._running, reason)
        self._running = ""

    async def attach(self, pid: str) -> AndroidView:
        await self._require_running(pid)
        client = ClientSession()
        host = "127.0.0.1:" + self.port
        try:
            async with client.get("http://" + host + "/json/list") as response:
                targets = parse_json_array(await response.read())
            # During a cold navigation Chromium can expose the outgoing launcher
            # alongside the product. Never evaluate in a hidden or unrelated page.
            pages: list[JsonObject] = []
            for target in targets:
                item = require_json_object(target)
                if item.get("type") != "page" or not str(item.get("url")).startswith(self.origins):
                    continue
                description = item.get("description")
                if isinstance(description, str) and description.startswith("{"):
                    info = parse_json_object(description)
                    if info.get("visible") is False or info.get("attached") is False:
                        continue
                pages.append(item)
            if len(pages) != 1:
                raise ConnectionError("Waiting for one visible WebView in " + pid)
            (page,) = pages
            path = urlsplit(str(page["webSocketDebuggerUrl"])).path
            assert path.startswith("/devtools/page/")
            return AndroidView(await client.ws_connect("ws://" + host + path), client)
        except BaseException:
            await client.close()
            raise

    async def screenshot(self, path: Path) -> None:
        remote = "/data/local/tmp/linnex-screen.png"
        _ = await self.adb("shell", "screencap", "-p", remote)
        _ = await self.adb("pull", remote, str(path))

    async def stage(self, path: Path) -> None:
        remote = "/sdcard/Download/" + path.name
        _ = await self.adb("push", str(path), remote)
        _ = await self.adb("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                           "-d", "file://" + remote)

    async def choose(self, name: str) -> None:
        async with asyncio.timeout(55):
            while True:
                root = await self._window()
                rows = [n for n in root.iter("node") if n.get("package", "").endswith(".documentsui")]
                for label in (name, "Downloads", "Show roots"):
                    for node in rows:
                        if label not in (node.get("text"), node.get("content-desc")):
                            continue
                        await self._tap(node)
                        if label == name:
                            return
                        break
                    else:
                        continue
                    break
                await asyncio.sleep(.5)
