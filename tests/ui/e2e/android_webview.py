"""Only the debug WebView of the explicitly launched Android emulator process."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from aiohttp import ClientSession, ClientWebSocketResponse, WSMessageTypeError

from core.types import JsonObject, parse_json_array, parse_json_object, require_json_object
from tests.ui.e2e.native_device import execute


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

    async def evaluate(self, expression: str) -> object:
        self.sequence += 1
        await self.connection.send_json({"method": "Runtime.evaluate", "id": self.sequence,
                                         "params": {"expression": expression, "returnByValue": True, "userGesture": True, "awaitPromise": True}})
        async with asyncio.timeout(15):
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
        self._launched: set[str] = set()
        self.first_route_ms: int = 0

    async def adb(self, *args: str) -> str:
        return await execute("adb", "-s", self.serial, *args)

    async def _window(self) -> ElementTree.Element:
        path = "/data/local/tmp/window.xml"
        # A transitioning window has no idle accessibility tree. Never read a prior dump.
        async with asyncio.timeout(30):
            while True:
                data = await self.adb("shell", f"rm -f {path}; uiautomator dump {path} >/dev/null; if test -s {path}; then cat {path}; fi")
                if data:
                    return ElementTree.fromstring(data)
                await asyncio.sleep(.25)

    async def _require_running(self, pid: str) -> None:
        if await self.adb("shell", "pidof", "-s", self.bundle, "||", "true") != pid:
            raise RuntimeError("Android process exited or was replaced")

    async def launch(self) -> str:
        _ = await self.adb("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN", "-c",
                           "android.intent.category.LAUNCHER", "-n", self.bundle + "/io.linnex.app.MainActivity")
        pid = await self.adb("shell", "pidof", "-s", self.bundle)
        assert pid.isdecimal() and pid not in self._launched
        self._launched.add(pid)
        # LaunchPanel.ready reports this after hiding the overlay and calling
        # reportFullyDrawn. An HTML progress indicator can outlive that panel.
        # Only the newly launched process may signal readiness.
        async with asyncio.timeout(75):
            while True:
                await self._require_running(pid)
                log = await self.adb("logcat", "-d", "-b", "main", "--pid=" + pid, "-v", "raw", "Linnex:I", "*:S")
                if match := re.search(r"^first_route_ms=(\d+)$", log, re.MULTILINE):
                    self.first_route_ms = int(match.group(1))
                    break
                await asyncio.sleep(.25)
        self.port = await self.adb("forward", "tcp:0", "localabstract:webview_devtools_remote_" + pid)
        return pid

    async def terminate(self) -> None:
        _ = await self.adb("shell", "am", "force-stop", self.bundle)
        if self.port:
            _ = await self.adb("forward", "--remove", "tcp:" + self.port)
            self.port = ""

    async def verify_stops(self) -> None:
        """Every process observed by this test must have exited by our force-stop."""
        pattern = rf"\bpid=(\d+)[^\n]*\n\s*process={re.escape(self.bundle)} (reason=[^\n]+)"
        async with asyncio.timeout(10):
            while True:
                report = await self.adb("shell", "dumpsys", "activity", "exit-info", self.bundle)
                exits = dict(re.findall(pattern, report))
                if self._launched.issubset(exits):
                    break
                await asyncio.sleep(.25)
        for pid in self._launched:
            assert "(FORCE STOP)" in exits[pid] and "status=0" in exits[pid], (pid, exits[pid])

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
                        x, y, right, bottom = map(int, re.findall(r"\d+", node.attrib["bounds"]))
                        _ = await self.adb("shell", "input", "tap", str((x + right) // 2), str((y + bottom) // 2))
                        if label == name:
                            return
                        break
                    else:
                        continue
                    break
                await asyncio.sleep(.5)
