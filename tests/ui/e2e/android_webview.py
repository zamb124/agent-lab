"""Only the debug WebView of the explicitly launched Android emulator process."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from aiohttp import ClientSession, ClientWebSocketResponse, WSMessageTypeError

from core.types import parse_json_array, parse_json_object, require_json_object
from tests.ui.e2e.native_device import execute


class AndroidView:
    def __init__(self, connection: ClientWebSocketResponse, client: ClientSession):
        self.connection: ClientWebSocketResponse = connection
        self.client: ClientSession = client
        self.sequence: int = 0

    async def close(self) -> None:
        _ = await self.connection.close()
        await self.client.close()

    async def evaluate(self, expression: str) -> object:
        self.sequence += 1
        await self.connection.send_json({"method": "Runtime.evaluate", "id": self.sequence,
                                         "params": {"expression": expression, "returnByValue": True, "userGesture": True}})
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
    def __init__(self, serial: str, bundle: str):
        if not re.fullmatch(r"emulator-\d+", serial):
            raise ValueError("A disposable emulator is required")
        self.serial: str = serial
        self.bundle: str = bundle
        self.port: str = ""

    async def adb(self, *args: str) -> str:
        return await execute("adb", "-s", self.serial, *args)

    async def launch(self) -> str:
        _ = await self.adb("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN", "-c",
                           "android.intent.category.LAUNCHER", "-n", self.bundle + "/io.linnex.app.MainActivity")
        pid = await self.adb("shell", "pidof", "-s", self.bundle)
        assert pid.isdecimal()
        self.port = await self.adb("forward", "tcp:0", "localabstract:webview_devtools_remote_" + pid)
        return pid

    async def terminate(self) -> None:
        _ = await self.adb("shell", "am", "force-stop", self.bundle)
        if self.port:
            _ = await self.adb("forward", "--remove", "tcp:" + self.port)
            self.port = ""

    async def attach(self, pid: str) -> AndroidView:
        if await self.adb("shell", "pidof", "-s", self.bundle) != pid:
            raise RuntimeError("Android process was replaced")
        client = ClientSession()
        host = "127.0.0.1:" + self.port
        try:
            async with client.get("http://" + host + "/json/list") as response:
                targets = parse_json_array(await response.read())
            pages = [page for target in targets if (page := require_json_object(target)).get("type") == "page"]
            if not pages:
                raise ConnectionError("WebView not ready for " + pid)
            (page,) = pages
            if urlsplit(str(page["url"])).hostname != "ui-gw0.lvh.me":
                raise ConnectionError("Still loading the local launcher")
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
                _ = await self.adb("shell", "uiautomator", "dump", "/data/local/tmp/picker.xml")
                root = ElementTree.fromstring(await self.adb("shell", "cat", "/data/local/tmp/picker.xml"))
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
