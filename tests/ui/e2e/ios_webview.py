"""Attach to a single debug WKWebView on a disposable iOS Simulator via Web Inspector."""

from __future__ import annotations

import asyncio
import json
import plistlib
import shutil
import uuid
from pathlib import Path

from aiohttp import ClientSession
from pydantic import BaseModel, TypeAdapter

from core.types import JsonObject, parse_json_object, require_json_object
from tests.ui.e2e.native_device import execute

_packet = TypeAdapter(dict[str, object])


async def simctl(*args: str) -> str:
    return await execute("xcrun", "simctl", *args)


class WebView:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, pid: str):
        self.reader: asyncio.StreamReader = reader
        self.writer: asyncio.StreamWriter = writer
        self.address: JsonObject = {
            "WIRConnectionIdentifierKey": str(uuid.uuid4()).upper(),
            "WIRApplicationIdentifierKey": "PID:" + pid,
        }
        self.target: str = ""
        self.sequence: int = 0

    @staticmethod
    async def socket_path(device: str) -> str:
        info = await simctl("spawn", device, "launchctl", "print", "user/501/com.apple.webinspectord")
        return info.split("RWI_LISTEN_SOCKET => ", 1)[1].split()[0]

    @classmethod
    async def attach(cls, path: str, pid: str) -> WebView:
        reader, writer = await asyncio.open_unix_connection(path)
        view = cls(reader, writer, pid)
        try:
            async with asyncio.timeout(10):
                await view._connect()
            return view
        except BaseException:
            writer.close()
            raise

    async def close(self) -> None:
        self.writer.close()
        await self.writer.wait_closed()

    async def _send(self, method: str, **params: object) -> None:
        packet = plistlib.dumps({"__selector": method, "__argument": params}, fmt=plistlib.FMT_BINARY)
        self.writer.write(len(packet).to_bytes(4, "big") + packet)
        await self.writer.drain()

    async def _receive(self) -> dict[str, object]:
        size = int.from_bytes(await self.reader.readexactly(4), "big")
        if not 0 < size <= 32 * 1024 * 1024:
            raise ValueError("Invalid Web Inspector frame")
        data = _packet.validate_python(plistlib.loads(await self.reader.readexactly(size)))
        return _packet.validate_python(data["__argument"])

    async def _connect(self) -> None:
        await self._send("_rpc_reportIdentifier:", WIRConnectionIdentifierKey=self.address["WIRConnectionIdentifierKey"])
        while True:
            event = await self._receive()
            if "WIRApplicationDictionaryKey" in event or event.get("WIRApplicationIdentifierKey") == self.address["WIRApplicationIdentifierKey"]:
                if event.get("WIRListingKey"):
                    listing = require_json_object(event["WIRListingKey"])
                    (page,) = listing.values()
                    self.address.update(WIRPageIdentifierKey=require_json_object(page)["WIRPageIdentifierKey"],
                                        WIRSenderKey=str(uuid.uuid4()).upper())
                    break
                await self._send("_rpc_forwardGetListing:", **self.address)
                await asyncio.sleep(.1)
        await self._send("_rpc_forwardSocketSetup:", **self.address, WIRMessageDataTypeChunkSupportedKey=False)
        while True:
            msg = await self._message()
            if msg.get("method") == "Target.targetCreated":
                target = require_json_object(require_json_object(msg["params"])["targetInfo"])
                if target["type"] == "page":
                    self.target = str(target["targetId"])
                    return

    async def _message(self) -> JsonObject:
        while True:
            data = (await self._receive()).get("WIRMessageDataKey")
            if isinstance(data, bytes):
                return parse_json_object(data)

    async def evaluate(self, expression: str) -> object:
        self.sequence += 2
        evaluation = {"id": self.sequence, "method": "Runtime.evaluate",
                      "params": {"expression": expression, "returnByValue": True, "userGesture": True}}
        command = {"id": self.sequence - 1, "method": "Target.sendMessageToTarget",
                   "params": {"targetId": self.target, "message": json.dumps(evaluation)}}
        await self._send("_rpc_forwardSocketData:", **self.address, WIRSocketDataKey=json.dumps(command).encode())
        async with asyncio.timeout(30):
            while True:
                msg = await self._message()
                if msg.get("method") != "Target.dispatchMessageFromTarget":
                    if msg.get("id") == self.sequence - 1 and msg.get("error"):
                        raise ConnectionError("Web Inspector lost the page")
                    continue
                nested = parse_json_object(str(require_json_object(msg["params"])["message"]))
                if nested.get("id") != self.sequence:
                    continue
                result = require_json_object(nested["result"])
                if result.get("wasThrown"):
                    raise RuntimeError("WKWebView evaluation failed")
                return require_json_object(result["result"]).get("value")


class _Element(BaseModel):
    rawIdentifier: str | None = None
    label: str | None = None
    type: str
    isVisible: str
    isEnabled: str
    rect: dict[str, float]
    children: list[_Element] | None = None

    def controls(self) -> list[_Element]:
        found: list[_Element] = [self] if self.type in {"Button", "Cell", "StaticText"} and self.isVisible == self.isEnabled == "1" else []
        for child in self.children or []:
            found.extend(child.controls())
        return found


class IOSDevice:
    def __init__(self, device: str, bundle: str):
        self.device: str = device
        self.bundle: str = bundle
        self.socket: str = ""

    async def launch(self) -> str:
        if not self.socket:
            self.socket = await WebView.socket_path(self.device)
        result = await simctl("launch", "--terminate-running-process", self.device, self.bundle)
        pid = result.split(": ")[-1]
        assert pid.isdecimal()
        return pid

    async def terminate(self) -> None:
        _ = await simctl("terminate", self.device, self.bundle)

    async def attach(self, pid: str) -> WebView:
        return await WebView.attach(self.socket, pid)

    async def screenshot(self, path: Path) -> None:
        _ = await simctl("io", self.device, "screenshot", str(path))

    async def stage(self, path: Path) -> None:
        data = Path(await simctl("get_app_container", self.device, self.bundle, "data"))
        _ = shutil.copyfile(path, data / "Documents" / path.name)

    async def choose(self, name: str) -> None:
        """XCTest taps the actual Files sheet. Resolve coordinates from the live accessibility tree."""
        async with ClientSession("http://127.0.0.1:18106", raise_for_status=True) as client:
            async with client.post("/session", json={"capabilities": {"alwaysMatch": {"shouldWaitForQuiescence": False}}}) as result:
                session = parse_json_object(await result.read())["sessionId"]
            assert isinstance(session, str)
            root = "/session/" + session

            async def tap(*labels: str, browse: bool = False) -> None:
                waiting = 0
                async with asyncio.timeout(65):
                    while True:
                        async with client.get(root + "/source?format=json") as response:
                            tree = _Element.model_validate(parse_json_object(await response.read())["value"])
                        elements = tree.controls()
                        target = next((c for c in elements if c.label in labels or c.rawIdentifier in labels), None)
                        control = target
                        if browse and not target:
                            # Files remembers the last folder. Let its listing settle before
                            # navigating, and never treat a title or the Back button as a row.
                            waiting += 1
                            if waiting >= 3:
                                cells = [c for c in elements if c.type == "Cell" and c.label]
                                control = next((c for c in cells if (c.label or "").split(",")[0].replace("\xa0", " ")
                                                in (tree.label, "На iPhone", "On My iPhone")), None)
                                if not control:
                                    control = next((c for c in elements if c.rawIdentifier == "BackButton"), None)
                                if not control:
                                    control = next((c for c in elements if c.type == "Button" and c.label in ("Обзор", "Browse")), None)
                                waiting = 0
                        if control:
                            rect = control.rect
                            coords = {a: round(rect[a] + rect[b] / 2) for a, b in (("x", "width"), ("y", "height"))}
                            async with client.post(root + "/wda/tap", json=coords) as clicked:
                                _ = await clicked.read()
                            if target:
                                return
                        await asyncio.sleep(.5)

            await tap("Прикрепить файлы", "Attach files")
            await tap("Choose Files", "Choose File", "Выбрать файлы", "Выбрать файл")
            stem = Path(name).stem
            await tap(stem + ", docx", stem, name, browse=True)
            await tap("Open", "Открыть")
