"""Transport acceptance on a disposable installation without a shared stack or stored device token."""

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, aclosing
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from httpx2 import TransportError
from websockets.exceptions import InvalidHandshake

from core.calendar.reminders import (
    SYNC_MEETING_FLAG_META,
    meeting_change,
    meeting_reminder,
)
from core.config import get_settings
from core.models.calendar_models import CalendarEvent, CalendarEventSource
from core.push.channels import PushChannels, build_push_channels
from core.push.fcm_service import FcmPushService
from core.push.message import PushMessage, PushOutcome
from core.push.models import PushSubscription
from core.push.presentation import PushPresentation
from core.push.products import product_catalog
from core.push.schemas import SubscribeRequest
from core.types import require_json_array, require_json_object
from core.utils.time import utcnow
from core.websocket.publisher import Notification, NotificationType
from mobile.scripts.firebase_profile import android_settings, firebase_status
from scripts.testing.resources import RESOURCE_DIR
from tests.fixtures.shared_setup import SharedSetup
from tests.ui.e2e.android_webview import AndroidDevice, AndroidView
from tests.ui.e2e.ios_webview import IOSDevice, timer_label
from tests.ui.e2e.native_device import PageView, execute


async def registration_token(view: PageView) -> str:
    async def build() -> str:
        return await execute(
            "node_modules/.bin/esbuild", "core/frontend/static/lib/pwa/native-token.ts",
            "--format=iife", "--global-name=registration", "--target=es2022",
        )

    # Only the immutable bridge is shared. Every installation registers its own token.
    directory = Path(os.environ.get(RESOURCE_DIR) or os.environ["LINNEX_SIM_DIR"])
    source = await SharedSetup(directory).native_registration(build)
    expression = ("(() => {" + source + "\nreturn registration.nativePushToken("
                  + "window.Capacitor.Plugins.PushNotifications, window.Capacitor.getPlatform())"
                  + ".catch(e => ({failure: e.message}));})()")
    if isinstance(view, AndroidView):
        token = await view.evaluate(expression, await_promise=True, timeout=65)
    else:
        token = await view.evaluate(expression, await_promise=True)
    if isinstance(token, dict):
        for reason in ("push service unavailable", "push registration timeout", "push registration failed"):
            if token == {"failure": reason}:
                raise AssertionError(reason)
    if not isinstance(token, str) or not token:
        raise AssertionError("Push registration failed")
    return token


class NativeSender:
    """One isolated transport per native session. Revalidate the installation on every send."""

    def __init__(self) -> None:
        self._channels: PushChannels | None = None
        self._clients: Path | None = None

    async def aclose(self) -> None:
        if self._channels is not None:
            await self._channels.aclose()

    async def send(
        self, device: IOSDevice | AndroidDevice, subscription: PushSubscription, message: PushMessage,
    ) -> None:
        scheme = "fcm" if isinstance(device, AndroidDevice) else "apns"
        if (subscription.keys.get("app_id") != device.bundle or not subscription.user_id.startswith("member_")
                or subscription.user_id != message.recipient_id
                or subscription.endpoint != scheme + ":" + subscription.keys["device_token"]):
            raise ValueError("Expected the installation of the temporary member")
        if isinstance(device, AndroidDevice):
            await device.require_disposable()
            if os.environ["LINNEX_SIM_PUSH"] != "fcm":
                raise ValueError("Expected the disposable Android emulator")
        if self._channels is None:
            if isinstance(device, AndroidDevice):
                settings, self._clients = android_settings()
            else:
                settings = get_settings()
                if not settings.push.apns_use_sandbox:
                    raise ValueError("Expected APNs Sandbox")
            self._channels = build_push_channels(settings)
        if isinstance(device, AndroidDevice) != (self._clients is not None):
            raise ValueError("Expected one push transport per native session")
        channel = self._channels.channel_for(subscription)
        if self._clients is not None and (
            not isinstance(channel, FcmPushService)
            or firebase_status(device.bundle, channel.project_id, False, self._clients) != "OK"
        ):
            raise ValueError("Firebase project mismatch")
        if channel is None or await channel.send(subscription, message) != PushOutcome.ACCEPTED:
            raise AssertionError("Provider did not accept the notification")


async def _connect(device: IOSDevice | AndroidDevice) -> PageView:
    pid = await device.launch_shell() if isinstance(device, AndroidDevice) else await device.launch()
    async with asyncio.timeout(75):
        while True:
            try:
                view = await device.attach(pid)
            except (TransportError, InvalidHandshake, asyncio.IncompleteReadError, ValueError, ConnectionError, TimeoutError):
                await asyncio.sleep(.5)
                continue
            if await view.evaluate("typeof window.Capacitor?.Plugins?.PushNotifications?.register === 'function'"):
                return view
            await view.close()
            await asyncio.sleep(.5)


async def _assert_open(view: PageView, action: str, *messages: PushMessage) -> None:
    # The transport run has no account. Inspect only what the real native plugin
    # delivered to the WebView, without navigating on behalf of a test user.
    entries = "performance.getEntriesByName('timer-open').map(entry => entry.detail)"
    async with asyncio.timeout(12):
        while not await view.evaluate(entries + f".length >= {len(messages)}"):
            await asyncio.sleep(.2)
    await asyncio.sleep(.5)
    assert await view.evaluate(entries) == [
        [action, message.event_id, message.recipient_id, message.company_id, message.url]
        for message in messages
    ]


def timer_meeting(event: str, user: str, company: str, path: str) -> CalendarEvent:
    now = utcnow()
    start = now + timedelta(minutes=15)
    return CalendarEvent(
        event_id=uuid4().hex, source_id=event, company_id=company, created_by_user_id=user,
        source=CalendarEventSource.PLATFORM, kind="meeting", title="План на день", timezone="UTC",
        start_at=start, end_at=start + timedelta(minutes=30), deep_link=path,
        metadata={SYNC_MEETING_FLAG_META: "1"},
        sync_join_reminder_sent_at=now,
    )


async def verify_remote_timer(
    device: IOSDevice | AndroidDevice, view: PageView, message: PushMessage, screenshot: Path,
    meeting: CalendarEvent, send: Callable[[PushMessage], Awaitable[None]],
) -> PushMessage:
    assert message.recipient_id and message.timer_thread()
    user = message.recipient_id
    revision = utcnow()
    deadline = revision + timedelta(minutes=37)
    moved = meeting.model_copy(update={
        "updated_at": revision, "start_at": deadline, "end_at": deadline + timedelta(minutes=30),
    })
    opened = [message]

    async def check_open() -> None:
        await _assert_open(view, "tap", *opened)

    async def change(end: bool) -> tuple[str, int]:
        now = utcnow()
        notification = meeting_change(moved, None, now) if end else meeting_change(meeting, moved, now)
        assert notification is not None
        update = PushMessage.from_notification(
            uuid4().hex, notification, company_id=meeting.company_id, recipient_id=user,
        )
        assert update.timer_thread() == message.timer_thread()
        await send(update)
        if not end:
            opened.append(update)
        return update.event_id, update.timer_version()

    if isinstance(device, AndroidDevice):
        await device.verify_timer(message.event_id, screenshot, remote=change,
                                  on_open=check_open if os.environ.get("LINNEX_SIM_OPEN_TIMER") == "1" else None)
    else:
        await device.verify_timer(screenshot, remote=change, expected=await timer_label(view.evaluate, deadline))
        await device.foreground()
    _, moved_message = opened
    return moved_message


async def _remote_timer(
    device: IOSDevice | AndroidDevice, view: PageView, subscription: PushSubscription, message: PushMessage, screenshot: Path,
    meeting: CalendarEvent, sender: NativeSender,
) -> None:
    device_keys = subscription.keys
    states = "performance.getEntriesByName('timer-registration').map(mark => mark.detail)"
    if isinstance(device, IOSDevice):
        async with asyncio.timeout(45):
            while True:
                data = await view.evaluate("window.Capacitor.Plugins.LinnexShell.timerRegistration()", await_promise=True)
                keys = require_json_object(data)
                if keys:
                    break
                await asyncio.sleep(.5)
        assert keys.get("timer_thread") == message.timer_thread() and keys.get("activity_token")
        request = SubscribeRequest.model_validate({"transport": "ios_apns", "keys": {**subscription.keys, **keys}})
        subscription.keys = request.keys
        async with asyncio.timeout(12):
            while not await view.evaluate(states + ".length"):
                await asyncio.sleep(.25)
        await device.foreground(from_app=True)
        await asyncio.sleep(1)
        assert await view.evaluate(states) == [True]
        if await view.evaluate("window.Capacitor.Plugins.LinnexShell.timerRegistration()", await_promise=True) != keys:
            raise AssertionError("The same timer changed registration on resume")

    async def deliver(update: PushMessage) -> None:
        await sender.send(device, subscription, update)

    stale = await verify_remote_timer(device, view, message, screenshot, meeting, deliver)
    # Only the isolated transport test can replay the identical accepted packet.
    # The authenticated scenario must retain normal server-side deduplication.
    if isinstance(device, AndroidDevice):
        assert message.recipient_id
        reopened = meeting.model_copy(update={"updated_at": utcnow(), "start_at": meeting.start_at + timedelta(minutes=1)})
        fresh = PushMessage.from_notification(
            uuid4().hex, meeting_reminder(reopened, "/calendar/", moved=True),
            company_id=meeting.company_id, recipient_id=message.recipient_id,
        )
        await device.verify_timer_replay(stale, fresh, deliver)
    else:
        async with asyncio.timeout(15):
            while not await view.evaluate(states + ".includes(false)"):
                await asyncio.sleep(.25)
        await asyncio.sleep(.5)
        assert await view.evaluate(states) == [True, False]
        assert await view.evaluate("window.Capacitor.Plugins.LinnexShell.timerRegistration()", await_promise=True) == {}
        print(device.bundle, "timer registration active → cleared")
        if os.environ.get("LINNEX_SIM_ISLAND") != "1":
            subscription.keys = device_keys
            repeat = screenshot.with_name(screenshot.stem + "-replay.png")
            async with device.banner(repeat, tap=False, timer=True):
                await deliver(stale)
            await device.verify_timer(repeat, rejected=True)
            await device.foreground()
            assert await view.evaluate(states) == [True, False]
            assert await view.evaluate("window.Capacitor.Plugins.LinnexShell.timerRegistration()", await_promise=True) == {}
            print(device.bundle, "· APNs повтор переноса после отмены, нажатие не вернуло таймер")


async def _verify(device: IOSDevice | AndroidDevice, view: PageView, screenshot: Path, sender: NativeSender) -> None:
    ios = isinstance(device, IOSDevice)
    push = "window.Capacitor.Plugins.PushNotifications"
    permissions = push + ".checkPermissions().then(result => result.receive)"
    if await view.evaluate(permissions, await_promise=True) != "granted":
        # Wait for the OS callback before querying the bridge again. Tapping
        # the permission sheet does not mean the WebView has resumed yet.
        request = push + ".requestPermissions().then(result => result.receive)"
        async with asyncio.TaskGroup() as group:
            if isinstance(device, AndroidDevice) and isinstance(view, AndroidView):
                decision = group.create_task(view.evaluate(request, await_promise=True, timeout=60))
                await device.allow_notifications()
            elif isinstance(device, IOSDevice):
                decision = group.create_task(view.evaluate(request, await_promise=True))
                await device.tap("Allow", "Разрешить")
            else:
                raise AssertionError("Unexpected device bridge")
        assert decision.result() == "granted"
        assert await view.evaluate(permissions, await_promise=True) == "granted"
    token = await registration_token(view)
    agent = await view.evaluate("navigator.userAgent")
    assert isinstance(agent, str) and (ios or "LinnexRichPush/1" in agent.split())
    request = SubscribeRequest(
        transport="ios_apns" if ios else "android_fcm",
        keys={"app_id": device.bundle, "device_token": token},
    )
    user = "member_" + uuid4().hex
    subscription = PushSubscription(
        push_subscription_id=str(uuid4()), user_id=user, endpoint=request.endpoint,
        keys=request.keys, platform=request.platform, user_agent=agent,
    )
    event = uuid4().hex
    remote = os.environ.get("LINNEX_SIM_ACTIVITY") == "1"
    image = "https://linnex.io/static/core/pwa/icons/icon-192x192.png"
    meeting = timer_meeting(event, user, "system", "/calendar/")
    cache = os.environ.get("LINNEX_SIM_CACHE") == "1"
    if remote or cache:
        meeting.metadata["reminder_image_url"] = image
        notification = meeting_reminder(meeting, "/calendar/")
        assert notification.presentation and notification.presentation.image_url == image
    else:
        notification = Notification(
            title="Задача выполнена", message="Открыть диалог", type=NotificationType.TASK_COMPLETED,
            service="flows", action_url="/flows/",
            presentation=PushPresentation(image_url=image, countdown_until=meeting.start_at),
        )
    message = PushMessage.from_notification(event, notification, company_id=meeting.company_id, recipient_id=user)
    if cache:
        assert isinstance(device, AndroidDevice) and not remote, "Run Android cache and remote timer separately"
        await view.close()

        async def deliver_revision() -> PushMessage:
            # Each cache probe is a distinct Calendar revision. Replaying one revision must be suppressed.
            revised = meeting.model_copy(update={"updated_at": utcnow()})
            update = PushMessage.from_notification(
                uuid4().hex, meeting_reminder(revised, "/calendar/"), company_id=meeting.company_id, recipient_id=user,
            )
            assert update.timer_thread() == message.timer_thread() and update.timer_version() > message.timer_version()
            await sender.send(device, subscription, update)
            return update

        await device.verify_preview_recovery(deliver_revision)
        return
    timer = remote or os.environ.get("LINNEX_SIM_TIMER") == "1"
    if ios and remote:
        assert await view.evaluate("""(async () => {
            const shell = window.Capacitor.Plugins.LinnexShell;
            await shell.addListener('timerChanged', async () => {
                const {activity_token, timer_thread} = await shell.timerRegistration();
                performance.mark('timer-registration', {detail: !!(activity_token && timer_thread)});
            });
            return true;
        })()""", await_promise=True) is True
    open_timer = os.environ.get("LINNEX_SIM_OPEN_TIMER") == "1"
    if open_timer:
        assert remote
        assert await view.evaluate("(async () => {await " + push + """.addListener('pushNotificationActionPerformed',
            ({actionId, notification: {data}}) => performance.mark('timer-open', {
                detail: [actionId, data.event_id, data.recipient_id, data.company_id, data.url]
            })); return true; })()""", await_promise=True) is True
    if isinstance(device, AndroidDevice):
        async def deliver_banner() -> PushMessage:
            await sender.send(device, subscription, message)
            return message

        mode = None
        if timer or os.environ.get("LINNEX_SIM_SLOW") == "1":
            mode = "interrupt" if os.environ.get("LINNEX_SIM_INTERRUPT") == "1" else "slow"
        _ = await device.rich_banner(screenshot, deliver_banner, mode=mode, timer=timer)
    else:
        async with device.banner(screenshot, tap=False, timer=timer):
            await sender.send(device, subscription, message)
    if timer:
        if ios and open_timer:
            await _assert_open(view, "LINNEX_OPEN_TRACK", message)
        if remote:
            await _remote_timer(device, view, subscription, message, screenshot, meeting, sender)
        elif isinstance(device, IOSDevice):
            await device.verify_timer(screenshot)
        else:
            await device.verify_timer(event, screenshot)
        print(device.bundle, "· таймер запущен и остановлен", screenshot)
        return
    result = await view.evaluate(push + """.getDeliveredNotifications().then(({notifications}) =>
        notifications.filter(n => (n.data.event_id ?? n.tag) === """ + json.dumps(event) + """)
            .map(n => [n.title, n.body, n.subtitle ?? '']))""", await_promise=True)
    entry, = require_json_array(result)
    row = require_json_array(entry)
    assert row[:2] == [message.title, message.message]
    assert not ios or row[2]
    print(device.bundle, "· один баннер с проверенным event_id", screenshot)


async def _run(sender: NativeSender) -> None:
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    serial = (directory / "udid").read_text().strip()
    android = os.environ["LINNEX_SIM_PUSH"] == "fcm"
    output = Path(os.environ.get("LINNEX_PUSH_EVIDENCE", str(directory)))
    products = product_catalog().products
    first = os.environ.get("LINNEX_SIM_FIRST")
    if first and first not in products:
        raise ValueError("Unknown first product")
    failures: list[Exception] = []
    # Keep every installation in the run, including when diagnosing order dependence.
    for name in sorted(products, key=lambda item: item != first):
        product = products[name]
        device = (AndroidDevice(serial, product.android, "https://localhost") if android
                  else IOSDevice(serial, product.ios))
        try:
            async with AsyncExitStack() as cleanup:
                _ = cleanup.push_async_callback(device.terminate)
                view = await _connect(device)
                _ = cleanup.push_async_callback(view.close)
                await _verify(device, view, output / f"{name}-{'android' if android else 'ios'}-push.png", sender)
        except Exception as error:
            error.add_note(f"Push delivery check for {name}")
            failures.append(error)
    if failures:
        raise ExceptionGroup("Native delivery checks failed", failures)


async def main() -> None:
    async with aclosing(NativeSender()) as sender:
        await _run(sender)


if __name__ == "__main__":
    asyncio.run(main())
