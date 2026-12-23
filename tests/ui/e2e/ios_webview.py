"""Attach to a single debug WKWebView on a disposable iOS Simulator via Web Inspector."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import plistlib
import shutil
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import ClientSession
from PIL import Image, ImageChops
from pydantic import BaseModel, TypeAdapter

from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import Instant, format_instant
from tests.fixtures.process import spawn_tool
from tests.ui.e2e.native_device import execute, launch_timings

_packet = TypeAdapter(dict[str, object])


async def timer_label(evaluate: Callable[[str], Awaitable[object]], deadline: Instant) -> str:
    """Use the simulator's own zone and rules, including DST at the deadline."""
    stamp = json.dumps(format_instant(deadline))
    label = await evaluate(f"""new Intl.DateTimeFormat("en-GB", {{
        timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }}).format(new Date({stamp}))""")
    assert isinstance(label, str) and len(label) == 5 and label[2] == ":"
    return label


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
            # launchd accepts the socket before webinspectord is ready. Keep this
            # connection within the caller's 75 s budget instead of repeatedly
            # disconnecting the last client while launchd is starting the relay.
            await view._send("_rpc_reportIdentifier:", WIRConnectionIdentifierKey=view.address["WIRConnectionIdentifierKey"])
            first = await view._receive()
            async with asyncio.timeout(10):
                await view._connect(first)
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

    async def _connect(self, event: dict[str, object]) -> None:
        while True:
            if "WIRApplicationDictionaryKey" in event or event.get("WIRApplicationIdentifierKey") == self.address["WIRApplicationIdentifierKey"]:
                if event.get("WIRListingKey"):
                    listing = require_json_object(event["WIRListingKey"])
                    (page,) = listing.values()
                    self.address.update(WIRPageIdentifierKey=require_json_object(page)["WIRPageIdentifierKey"],
                                        WIRSenderKey=str(uuid.uuid4()).upper())
                    break
                await self._send("_rpc_forwardGetListing:", **self.address)
                await asyncio.sleep(.1)
            event = await self._receive()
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

    async def evaluate(self, expression: str, *, await_promise: bool = False) -> object:
        result = await self._runtime("evaluate", {
            "expression": expression, "returnByValue": not await_promise, "userGesture": True,
        })
        if not await_promise:
            return result.get("value")
        promise = result["objectId"]
        try:
            resolved = await self._runtime("awaitPromise", {"promiseObjectId": promise, "returnByValue": True})
            return resolved.get("value")
        finally:
            _ = await self._runtime("releaseObject", {"objectId": promise})

    async def _runtime(self, method: str, params: JsonObject) -> JsonObject:
        self.sequence += 2
        evaluation = {"id": self.sequence, "method": "Runtime." + method, "params": params}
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
                if "error" in nested:
                    raise RuntimeError(f"Web Inspector Runtime.{method} failed: {nested['error']}")
                result = require_json_object(nested["result"])
                if result.get("wasThrown"):
                    raise RuntimeError("WKWebView evaluation failed")
                return {} if method == "releaseObject" else require_json_object(result["result"])


class _Element(BaseModel):
    rawIdentifier: str | None = None
    label: str | None = None
    type: str
    isVisible: str
    isEnabled: str
    rect: dict[str, float]
    children: list[_Element] | None = None

    # WebKit exposes a button with aria-haspopup="listbox" as XCUIElementTypeOther.
    def controls(self, kinds: tuple[str, ...] = ("Button", "Cell", "StaticText", "Other")) -> list[_Element]:
        found: list[_Element] = [self] if self.type in kinds and self.isVisible == self.isEnabled == "1" else []
        for child in self.children or []:
            found.extend(child.controls(kinds))
        return found


class IOSDevice:
    def __init__(self, device: str, bundle: str):
        self.device: str = device
        self.bundle: str = bundle
        self.socket: str = ""
        self.foreground_pid: str = ""
        self._launched: set[str] = set()

    async def launch(self) -> str:
        if not self.socket:
            self.socket = await WebView.socket_path(self.device)
        result = await simctl("launch", "--terminate-running-process", self.device, self.bundle)
        pid = result.split(": ")[-1]
        assert pid.isdecimal() and pid not in self._launched
        self._launched.add(pid)
        return pid

    async def launch_timings(self, pid: str) -> dict[str, int]:
        assert pid in self._launched
        predicate = f'processIdentifier == {pid} AND eventMessage BEGINSWITH "first_route_ms="'
        log = await simctl("spawn", self.device, "log", "show", "--style", "compact", "--info",
                           "--last", "2m", "--predicate", predicate)
        return launch_timings(log)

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
        await self.tap("Прикрепить файлы", "Attach files")
        await self.tap("Choose Files", "Choose File", "Выбрать файлы", "Выбрать файл")
        stem = Path(name).stem
        await self.tap(stem + ", docx", browse=True)
        await self.tap("Open", "Открыть")

    @asynccontextmanager
    async def _session(self) -> AsyncGenerator[tuple[ClientSession, str]]:
        port = int(os.environ.get("TEST_RUNNER_USE_PORT", "18106"))
        async with ClientSession(f"http://127.0.0.1:{port}", raise_for_status=True) as client:
            options = {"shouldWaitForQuiescence": False, "waitForIdleTimeout": 0}
            async with client.post("/session", json={"capabilities": {"alwaysMatch": options}}) as result:
                session = parse_json_object(await result.read())["sessionId"]
            assert isinstance(session, str)
            yield client, "/session/" + session

    @asynccontextmanager
    async def banner(
        self, screenshot: Path, on_tap: Callable[[], None] | None = None,
        on_foreground: Callable[[], None] | None = None, *, tap: bool = True,
        before_tap: Callable[[], Awaitable[None]] | None = None, timer: bool = False,
    ) -> AsyncGenerator[None]:
        """SpringBoard's banner disappears faster than a full XCTest snapshot under load."""
        async with self._session() as (client, root):
            stream = await spawn_tool(
                "xcrun", "simctl", "spawn", self.device, "log", "stream", "--style", "compact",
                "--predicate", 'process == "SpringBoard" AND eventMessage CONTAINS "did appear as banner"',
                stdout=asyncio.subprocess.PIPE,
            )
            try:
                assert stream.stdout is not None
                async with client.post("/wda/homescreen", json={}) as response:
                    _ = await response.read()
                yield
                async with asyncio.timeout(60):
                    while line := await stream.stdout.readline():
                        if b"Presentable did appear as banner:" in line:
                            break
                    else:
                        raise AssertionError("SpringBoard did not present a notification")
                # Center of the iPhone 17 banner in points. Verify the foreground bundle,
                # the exact destination and the switch request independently of the tap.
                # Reuse the XCTest connection. Waiting for simctl to exit after
                # it writes the image can outlast the banner on a busy Mac.
                await self._capture(client, screenshot)
                if timer:
                    drag = {"fromX": 195, "fromY": 92, "toX": 195, "toY": 443, "duration": .1}
                    async with client.post(root + "/wda/dragfromtoforduration", json=drag) as expanded:
                        _ = await expanded.read()
                    await asyncio.sleep(.7)
                    await self._capture(client, screenshot.with_suffix(".actions.png"))
                    tree = await self._tree(client, root)
                    buttons = tree.controls(("Button",))
                    track, = [c for c in buttons if c.label in ("Запустить таймер", "Start timer")]
                    combined, = [c for c in buttons if c.label in ("Открыть с таймером", "Open with timer")]
                    if on_tap:
                        on_tap()
                    await self._press(client, root, combined if os.environ.get("LINNEX_SIM_OPEN_TIMER") == "1" else track)
                elif tap:
                    if before_tap:
                        await before_tap()
                    if on_tap:
                        on_tap()
                    async with client.post(root + "/wda/tap", json={"x": 195, "y": 93}) as clicked:
                        _ = await clicked.read()
                self.foreground_pid = await self._active_pid(client, root, activate=not (tap or timer))
                if on_foreground:
                    on_foreground()
            finally:
                if stream.returncode is None:
                    stream.terminate()
                _ = await stream.wait()

    @staticmethod
    async def _capture(client: ClientSession, path: Path) -> None:
        async with asyncio.timeout(30), client.get("/screenshot") as frame:
            encoded = parse_json_object(await frame.read())["value"]
        assert isinstance(encoded, str)
        png = base64.b64decode(encoded, validate=True)
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        _ = path.write_bytes(png)

    @staticmethod
    async def _tree(client: ClientSession, root: str) -> _Element:
        async with client.get(root + "/source?format=json") as response:
            return _Element.model_validate(parse_json_object(await response.read())["value"])

    @staticmethod
    async def _press(client: ClientSession, root: str, control: _Element, origin: _Element | None = None) -> None:
        coords = {a: round((origin.rect[a] if origin else 0) + control.rect[a] + control.rect[b] / 2)
                  for a, b in (("x", "width"), ("y", "height"))}
        async with client.post(root + "/wda/tap", json=coords) as clicked:
            _ = await clicked.read()

    async def _stop_in_island(self, client: ClientSession, root: str, screenshot: Path) -> None:
        # On the disposable iPhone 17, SpringBoard exposes the lock-screen widget but
        # not always the expanded island controls to XCTest. Locate the stop glyph
        # in the rendered island and verify removal independently in Notification Center.
        async with client.post("/wda/homescreen", json={}) as home:
            _ = await home.read()
        await asyncio.sleep(1)
        hold = {"x": 201, "y": 35, "duration": 1.1}
        async with client.post(root + "/wda/touchAndHold", json=hold) as expanded:
            _ = await expanded.read()
        await asyncio.sleep(.5)
        path = screenshot.with_suffix(".island.png")
        await self._capture(client, path)
        with Image.open(path) as image:
            assert image.size == (1206, 2622)
            # Only the trailing control in the bottom row. Below 110 pt the
            # launcher icons also contain cyan and are not part of the widget.
            area = image.crop((900, 180, 1100, 330))
            aqua = ImageChops.subtract(area.getchannel("G"), area.getchannel("R"))
            mask = aqua.point([0] * 76 + [255] * 180)
            bounds = mask.getbbox()
        assert bounds, "Missing stop button on Dynamic Island"
        left, top, right, bottom = bounds
        width, height = right - left, bottom - top
        assert 36 <= width <= 48 and abs(width - height) <= 2, bounds
        assert mask.histogram()[255] >= width * height * .9, "Expected a filled square"
        coords = {"x": round((900 + (left + right) / 2) / 3), "y": round((180 + (top + bottom) / 2) / 3)}
        async with client.post(root + "/wda/tap", json=coords) as pressed:
            _ = await pressed.read()
        await asyncio.sleep(1)

    async def verify_timer(
        self, screenshot: Path, *, remote: Callable[[bool], Awaitable[tuple[str, int]]] | None = None, expected: str = "",
        rejected: bool = False,
    ) -> None:
        async with self._session() as (client, root):
            await asyncio.sleep(2)
            async with client.post("/wda/homescreen", json={}) as home:
                _ = await home.read()
            await asyncio.sleep(1)
            async def open_center() -> None:
                drag = {"fromX": 110, "fromY": 1, "toX": 108, "toY": 735, "duration": .2}
                async with client.post(root + "/wda/dragfromtoforduration", json=drag) as center:
                    _ = await center.read()
                await asyncio.sleep(1)

            def in_center(tree: _Element) -> bool:
                return any(c.rawIdentifier == "SBCoverSheetWindow" for c in tree.controls(("Window",)))

            async def confirm_empty() -> None:
                async with asyncio.timeout(35):
                    empty_frames = 0
                    while empty_frames < 2:
                        await asyncio.sleep(1)
                        tree = await self._tree(client, root)
                        if not in_center(tree):
                            empty_frames = 0
                            await open_center()
                        elif any(c.rawIdentifier == "activity-content-view" for c in tree.controls()):
                            if rejected:
                                raise AssertionError("An obsolete banner restarted a cancelled activity")
                            empty_frames = 0
                        else:
                            empty_frames += 1

            try:
                await open_center()
                if rejected:
                    await confirm_empty()
                    await self._capture(client, screenshot.with_suffix(".empty.png"))
                    return
                async with asyncio.timeout(45):
                    while True:
                        tree = await self._tree(client, root)
                        if not in_center(tree):
                            await open_center()
                            continue
                        cards = [c for c in tree.controls() if c.rawIdentifier == "activity-content-view"]
                        if not cards:
                            await asyncio.sleep(1)
                            continue
                        card, = cards
                        buttons = tree.controls(("Button",))
                        allow = [b for b in buttons if b.label in ("Разрешить", "Allow", "Разрешать всегда", "Always Allow", "Allow Always")]
                        if allow:
                            permission, = allow
                            await self._press(client, root, permission)
                            await asyncio.sleep(2)
                            continue
                        stop, = [b for b in card.controls(("Button",)) if b.label in ("Остановить таймер", "Stop timer")]
                        assert any(t.label in ("Таймер", "Timer") for t in card.controls(("StaticText",)))
                        break
                await self._capture(client, screenshot.with_suffix(".activity.png"))
                if remote:
                    assert expected and not any(c.label == expected for c in card.controls())
                    _ = await remote(False)
                    async with asyncio.timeout(35):
                        while True:
                            await asyncio.sleep(1)
                            updated = await self._tree(client, root)
                            active, = [c for c in updated.controls() if c.rawIdentifier == "activity-content-view"]
                            if any(c.label == expected for c in active.controls()):
                                break
                    await self._capture(client, screenshot.with_suffix(".updated.png"))
                    if os.environ.get("LINNEX_SIM_ISLAND") == "1":
                        await self._stop_in_island(client, root, screenshot)
                        await open_center()
                    else:
                        _ = await remote(True)
                else:
                    # WidgetKit exposes controls in the card's local coordinate system.
                    await self._press(client, root, stop, card)
                await confirm_empty()
            finally:
                async with client.post("/wda/homescreen", json={}) as home:
                    _ = await home.read()

    async def _active_pid(self, client: ClientSession, root: str, *, activate: bool) -> str:
        async with asyncio.timeout(30):
            if activate:
                async with client.post(root + "/wda/apps/activate", json={"bundleId": self.bundle}) as activated:
                    assert activated.status == 200
            while True:
                async with client.get("/wda/activeAppInfo") as info:
                    app = require_json_object(parse_json_object(await info.read())["value"])
                if app["bundleId"] == self.bundle:
                    pid = str(app["pid"])
                    assert pid.isdecimal()
                    return pid
                await asyncio.sleep(.25)

    async def foreground(self, *, from_app: bool = False) -> None:
        """Resume the existing observer, without launching a new process."""
        async with self._session() as (client, root):
            if from_app:
                async with client.post("/wda/homescreen", json={}) as home:
                    _ = await home.read()
                await asyncio.sleep(1)
            assert await self._active_pid(client, root, activate=True) == self.foreground_pid

    async def retry_visible(self, *, title: str | None = None) -> bool:
        async with self._session() as (client, root):
            tree = await self._tree(client, root)
            if title and not any(c.label == title for c in tree.controls(("StaticText",))):
                return False
            buttons = [c for c in tree.controls(("Button",)) if c.label == "Повторить"]
            assert len(buttons) <= 1
            return len(buttons) == 1

    async def press_retry(self) -> None:
        await self.tap("Повторить")

    async def tap(self, *labels: str, browse: bool = False) -> None:
        async with self._session() as (client, root):
            waiting = 0
            async with asyncio.timeout(65):
                while True:
                    tree = await self._tree(client, root)
                    elements = tree.controls()
                    if browse:
                        # XCTest exposes the underlying chat during the sheet transition.
                        # A previous attachment has the same filename. Only Files owns the cell.
                        target = next((c for c in elements if c.type == "Cell" and (
                            c.rawIdentifier == labels[0] or (c.label or "").startswith(labels[0] + ",")
                        )), None)
                    else:
                        target = next((c for c in elements if c.label in labels or c.rawIdentifier in labels), None)
                    control = target
                    if browse and target:
                        # In icon view the cell centre can land on the editable caption.
                        control = max(target.controls(("Image",)), key=lambda c: c.rect["width"] * c.rect["height"], default=target)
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
                        await self._press(client, root, control)
                        if target:
                            return
                    await asyncio.sleep(.5)
