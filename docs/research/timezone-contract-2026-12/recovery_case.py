"""Изолированная проверка. Запуск через recovery.py."""

import asyncio
import json
import os
import sys
from datetime import UTC, timedelta
from urllib.parse import urlsplit

import httpx2
from oxyde import db
from oxyde.migrations import apply_migrations
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from apps.realtime.models.platform_event_log import PlatformEventLog
from apps.realtime.services.bus_service import RealtimeBusService
from apps.realtime.services.command_dispatcher import CommandDispatcher
from apps.realtime.services.notifications import (
    PushConsumer,
    delivery_audience,
    personal_notification,
)
from apps.sync.models.call_link import SyncCallLink
from apps.sync.models.calls import CallLinkCreate
from apps.sync.services.call_link_service import SyncCallLinkService
from apps.sync.services.call_sessions import CallSessions
from apps.sync.services.channel_service import SyncChannelService
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from apps.sync.ws_presence import SyncPresenceService
from core.api.calendar import CalendarUpsertRequest
from core.authz.bootstrap import bootstrap_openfga
from core.authz.factory import build_authz_service
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.calendar.reminders import (
    calendar_notification_id,
    finish_reminder,
    meeting_change,
    meeting_reminder,
)
from core.calendar.service import CalendarService
from core.clients.redis_client import RedisClient
from core.clients.service_client import ServiceClient
from core.config import get_settings
from core.config.models import DatabaseConfig, EventsConfig, OpenFGAConfig, RealtimeConfig
from core.di.platform import billing_service
from core.events.consumer import PlatformEventGroupConsumer
from core.events.contract import PLATFORM_EVENTS_DLQ, PLATFORM_EVENTS_STREAM, PlatformEvent
from core.events.redis_client import PlatformEventsRedis, install_platform_events_redis
from core.integrations.oauth_service import OAuthService
from core.models.calendar_models import CalendarAttendee, CalendarEvent, CalendarEventSource
from core.models.identity_models import Company, User
from core.namespace import NamespaceService
from core.platform_brand.resolver import BrandResolver, install_brand_resolver, reset_brand_resolver
from core.push.channels import build_push_channels, install_push_channels
from core.push.message import PushMessage
from core.realtime.submit import bind_local_event_ingest
from core.short_links.service import ShortLinkService
from core.types import parse_json_object, require_json_array, require_json_object
from core.utils.background import finish_background_task
from core.utils.time import epoch_microseconds, epoch_seconds, format_instant, utcnow
from core.websocket.publisher import Notification, notify_users

from .recovery import docker, port

COMPANY = "utc-company"
MEETING = "utc-meeting"
IMAGE = "https://linnex.io/static/core/pwa/icons/icon-192x192.png"


async def connect_databases(first: bool) -> None:
    base = os.environ["PROBE_PG"]
    urls = {key: base + key for key in ("shared", "sync", "realtime")}
    if first:
        for name, url in urls.items():
            await db.init(default=url)
            try:
                chain = await apply_migrations(f"migrations/{name}")
                assert chain and await apply_migrations(f"migrations/{name}") == []
                print("OK migrations", name, chain[-1])
            finally:
                await db.close()
    await db.init(default=urls["shared"], shared=urls["shared"], sync=urls["sync"], realtime=urls["realtime"])


async def probe_authz() -> AuthzService:
    url = f"http://127.0.0.1:{port(os.environ['PROBE_FGA'], 8080)}"
    store, model = await bootstrap_openfga(api_url=url, api_token="", store_id="")
    return build_authz_service(
        OpenFGAConfig(
            enabled=True,
            api_url=url,
            store_id=store,
            authorization_model_id=model,
        )
    )


async def create_meeting(redis: RedisClient, authz: AuthzService) -> CalendarEvent:
    settings = get_settings()
    owner = User(
        user_id="owner", name="Owner", active_company_id=COMPANY, companies={COMPANY: ["owner"]}
    )
    for company_id in (COMPANY, "other"):
        _ = await Company.set(
            Company(
                company_id=company_id,
                name=f"UTC {company_id}",
                members={"owner": ["owner"], "reader": ["member"]},
            )
        )
    access = SyncChannelAccessService(authz)
    billing = billing_service.function(settings.billing)
    assert isinstance(billing, BillingService)
    links = SyncCallLinkService(
        authz,
        CallSessions(redis, DatabaseConfig(sync_url=os.environ["PROBE_PG"] + "sync")),
        access,
        ShortLinkService(),
        SyncChannelService(
            authz,
            access,
            NamespaceService(authz),
            SyncPresenceService(redis),
        ),
        billing,
        settings.calls,
    )
    start = (utcnow() + timedelta(minutes=15)).replace(microsecond=123456)
    end = start + timedelta(hours=1)
    request = CalendarUpsertRequest.model_validate_json(
        json.dumps(
            {
                "kind": "meeting",
                "title": "UTC meeting",
                "timezone": "Asia/Kathmandu",
                "start_at": format_instant(start),
                "end_at": format_instant(end),
            }
        )
    )
    link = await links.create_link(
        CallLinkCreate(
            calendar_event_id=MEETING,
            scheduled_title=request.title,
            scheduled_start_at=request.start_at,
            scheduled_end_at=request.end_at,
            calendar_member_user_ids=["reader"],
        ),
        user=owner,
        company_id=COMPANY,
    )
    stored = await SyncCallLink.find_by_calendar_event(COMPANY, MEETING)
    assert stored and stored.scheduled_start_at == start and stored.scheduled_end_at == end
    assert stored.link_token == link.link_token and link.scheduled_start_at == start
    assert await SyncCallLink.find_by_calendar_event("other", MEETING) is None
    event = CalendarEvent(
        event_id=MEETING,
        source_id=MEETING,
        source=CalendarEventSource.PLATFORM,
        company_id=COMPANY,
        created_by_user_id=owner.user_id,
        title=request.title,
        kind=request.kind,
        timezone=request.timezone,
        attendees=[CalendarAttendee(attendee_id="reader")],
        start_at=start,
        end_at=end,
        deep_link=link.join_url,
        metadata={
            "sync_link_token": link.link_token,
            "sync_channel_id": link.channel_id,
            "sync_meeting": "1",
            "reminder_image_url": IMAGE,
        },
    )
    await CalendarEvent.merge_by_event_id(event)
    print("OK Calendar UTC -> Sync link + OpenFGA + short link")
    return event


async def pending() -> CalendarEvent:
    now = utcnow()
    (row,) = await CalendarEvent.list_unsent_platform_meeting_reminders_by_start_at_asc(
        window_start=now,
        window_end=now + timedelta(minutes=16),
        limit=5,
    )
    assert row.start_at.tzinfo == UTC and row.start_at.microsecond == 123456
    return row


async def exercise(first: bool) -> None:
    config = get_settings()
    redis_cid = os.environ["PROBE_REDIS"]
    cf_url = f"http://127.0.0.1:{port(os.environ['PROBE_CF'], 8000)}/api"
    assert config.realtime.centrifugo_api_url == cf_url
    assert config.server.platform_public_base_url == "https://calendar.example.test"
    url = f"redis://127.0.0.1:{port(redis_cid, 6379)}/0"
    redis = RedisClient(url)
    assert (
        docker("inspect", "-f", '{{index .Config.Labels "linnex.test"}}', redis_cid)
        == "calendar-recovery"
    )
    await connect_databases(first)
    bus_redis = PlatformEventsRedis(DatabaseConfig(redis_url=url), EventsConfig())
    install_platform_events_redis(bus_redis)
    settings = RealtimeConfig(sweeper_interval_seconds=1)
    dispatcher = CommandDispatcher(settings)
    authz = await probe_authz()
    bus = RealtimeBusService(settings, dispatcher, authz)
    bind_local_event_ingest(bus.ingest)
    calendar = CalendarService(
        OAuthService(redis, config.server), ServiceClient(), config.calendar_sync, config.server
    )
    install_brand_resolver(
        BrandResolver(
            platform_brands=config.platform_brands,
            primary_platform_domain=config.primary_platform_domain,
            auth=config.auth,
            push=config.push,
            server=config.server,
        )
    )
    try:
        if first:
            _ = await create_meeting(redis, authz)
        event = await pending()
        key = calendar_notification_id(event, "start")
        assert event.deep_link
        if first:
            _ = docker("stop", "-t", "3", redis_cid)
            try:
                _ = await calendar.send_sync_meeting_reminder(event, event.deep_link)
            except RedisConnectionError:
                pass
            else:
                raise AssertionError("Publication succeeded with Redis stopped")
            row = await PlatformEventLog.get(key)
            assert row and row.publication_cursor == 0
            assert (await pending()).sync_join_reminder_sent_at is None
            print("OK PostgreSQL committed before real Redis outage, no false receipt")
            return
        if sys.argv[1] == "outage":
            cf = os.environ["PROBE_CF"]
            assert (
                docker("inspect", "-f", '{{index .Config.Labels "linnex.test"}}', cf)
                == "calendar-recovery"
            )
            _ = docker("stop", "-t", "3", cf)
            try:
                _ = await calendar.send_sync_meeting_reminder(event, event.deep_link)
            except RuntimeError as exc:
                assert isinstance(exc.__cause__, httpx2.HTTPError), str(exc)
            else:
                raise AssertionError("Publication succeeded with Centrifugo stopped")
            row = await PlatformEventLog.get(key)
            assert row and row.publication_cursor == 1
            assert (await pending()).sync_join_reminder_sent_at is None
            print("OK Redis confirmed, Centrifugo stopped, no false receipt")
            return
        if sys.argv[1] == "publish":
            await push_group(redis, authz).prepare()
            _ = await bus.ingest(await bus.get_event(key))
            raise AssertionError("Missing PostgreSQL barrier")
        await verify_restart(bus, calendar, redis, event, key, url, authz)
    finally:
        reset_brand_resolver()
        await authz.close()
        await dispatcher.aclose()
        await bus_redis.aclose()
        await redis.close()
        await db.close()


def push_group(redis: RedisClient, authz: AuthzService) -> PlatformEventGroupConsumer:
    return PlatformEventGroupConsumer(
        group="realtime",
        consumer_name="calendar-probe",
        on_event=PushConsumer(redis, authz).handle_event,
    )


def verify_timer_packets(push: PushMessage, event: CalendarEvent, *, ended: bool = False) -> None:
    version = 2 * epoch_microseconds(event.updated_at) + int(ended)
    thread = push.timer_thread()
    assert thread
    android = {**push.native_metadata(), **push.presentation_fields()}
    alert = push.apns_payload()
    aps = alert["aps"]
    assert isinstance(aps, dict) and aps["thread-id"] == thread
    now = epoch_seconds(utcnow())
    deadline = epoch_seconds(event.start_at)
    for packet in (android, alert):
        assert packet["timer_thread"] == thread and packet["timer_version"] == str(version)
        if ended:
            assert packet["timer_end"] == "1" and "countdown" not in packet
        else:
            assert packet["countdown"] == str(deadline) and "timer_end" not in packet
    activity = push.activity_payload(now)
    assert activity and isinstance(activity["aps"], dict)
    assert activity["aps"]["event"] == ("end" if ended else "update")
    assert activity["aps"]["content-state"] == {
        "timerVersion": version, "deadlineUnix": now if ended else deadline,
    }


async def verify_restart(
    bus: RealtimeBusService,
    calendar: CalendarService,
    redis: RedisClient,
    event: CalendarEvent,
    key: str,
    url: str,
    authz: AuthzService,
) -> None:
    config = get_settings()
    snapshot = await bus.get_event(key)
    assert event.deep_link and snapshot.company_id == COMPANY
    assert snapshot.delivery and snapshot.delivery.user_ids == ["owner", "reader"]
    await asyncio.sleep(1.1)
    winners = await asyncio.gather(*(bus.recover_publications() for _ in range(8)))
    assert sum(winners) == 1, winners
    row = await PlatformEventLog.get(key)
    assert row and row.publication_cursor is None
    assert await bus.recover_publications() == 0
    results = await asyncio.gather(
        *(calendar.send_sync_meeting_reminder(event, event.deep_link) for _ in range(8))
    )
    assert sum(results) == 2 and results.count(2) == 1
    assert await calendar.send_sync_meeting_reminder(event, event.deep_link) == 0
    saved = await CalendarEvent.by_event_id(COMPANY, event.event_id)
    assert saved and saved.sync_join_reminder_sent_at == saved.updated_at
    assert (await bus.get_event(key)) == snapshot
    assert (
        await PlatformEventLog.objects.filter(company_id=COMPANY, type=snapshot.type).count() == 1
    )
    print("OK restart, 8 concurrent recoveries, 8 scheduler retries, one event, one receipt")
    await verify_transports(url, [snapshot])
    print("OK one stream entry, one private publication per recipient, outsider excluded")
    payload = snapshot.payload
    assert isinstance(payload, dict)
    notice = Notification.model_validate({**payload, "type": payload["kind"]})
    assert "start_at" not in notice.data
    assert notice.presentation and notice.presentation.timer_revision == event.updated_at
    assert notice.presentation.model_dump(mode="json")["countdown_until"] == format_instant(event.start_at)
    assert notice.presentation and notice.presentation.countdown_until == event.start_at
    assert notice.presentation.image_url == IMAGE
    assert notice.action_url == event.deep_link and notice.created_at.tzinfo == UTC
    assert snapshot.delivery and snapshot.delivery.user_ids
    messages = [
        PushMessage.from_notification(key, notice, company_id=COMPANY, recipient_id=user)
        for user in snapshot.delivery.user_ids
    ]
    deadline = epoch_seconds(event.start_at)
    for push in messages:
        verify_timer_packets(push, event)
        assert push.expires_at == deadline
        assert push.activity_payload(deadline) is None
        assert push.activity_payload(deadline - 1) is not None
    assert messages[0].timer_thread() != messages[1].timer_thread()
    print(
        "OK PushConsumer, APNs/Android countdown, scoped timers and exact expiry. No device delivery."
    )

    channels = build_push_channels(config)
    install_push_channels(channels)
    task = asyncio.create_task(push_group(redis, authz).run())
    try:
        await check_group(url, 1)
        changes = await verify_reschedule(calendar, bus, saved, messages[0])
        await verify_transports(url, [snapshot, *changes])
        await check_group(url, 3)
        await verify_delayed(bus, url, saved, [snapshot, *changes], authz)
    finally:
        await finish_background_task(task)
        await channels.aclose()


def stream_reader(url: str) -> Redis:
    address = urlsplit(url)
    assert address.hostname == "127.0.0.1" and address.port and address.path == "/0"
    return Redis(host=address.hostname, port=address.port, decode_responses=True)


async def check_group(url: str, count: int) -> None:
    async with stream_reader(url) as client, asyncio.timeout(30):
        while True:
            (group,) = await client.xinfo_groups(PLATFORM_EVENTS_STREAM)
            if group["lag"] == 0 and group["pending"] == 0:
                assert group["name"] == "realtime" and group["entries-read"] == count, group
                assert await client.xlen(PLATFORM_EVENTS_DLQ) == 0
                break
            await asyncio.sleep(0.05)
    print(f"OK PushConsumer Redis group read {count}, pending 0, DLQ 0")


async def verify_transports(
    url: str, events: list[PlatformEvent], *, visible: dict[str, list[PlatformEvent]] | None = None
) -> None:
    config = get_settings()
    async with stream_reader(url) as client:
        entries = await client.xrange(PLATFORM_EVENTS_STREAM)
        assert entries
        records: list[PlatformEvent] = []
        for _, fields in entries:
            assert fields
            records.append(PlatformEvent.model_validate_json(fields["event"]))
        assert records == events
    assert config.realtime.centrifugo_api_key
    async with httpx2.AsyncClient() as client:
        for user in ("owner", "reader", "outsider"):
            result = await client.post(
                config.realtime.centrifugo_api_url + "/history",
                headers={"X-API-Key": config.realtime.centrifugo_api_key},
                json={"channel": "user:" + user, "limit": 100},
            )
            _ = result.raise_for_status()
            response = require_json_object(parse_json_object(result.content)["result"])
            history = require_json_array(response.get("publications", []))
            frames = (
                (visible[user] if visible is not None else events) if user != "outsider" else []
            )
            expected = [json.loads(e.ws_frame_json()) for e in frames]
            assert [require_json_object(p)["data"] for p in history] == expected, (user, len(history))


async def verify_delayed(
    bus: RealtimeBusService,
    url: str,
    saved: CalendarEvent,
    history: list[PlatformEvent],
    authz: AuthzService,
) -> None:
    async def recipients(event: PlatformEvent) -> set[str]:
        notice = personal_notification(event)
        assert notice is not None
        return await delivery_audience(event, authz) or set()

    start, move, cancel = history
    # Проверяем границу шины, а не только конструктор уведомления у отправителя.
    assert isinstance(move.payload, dict)
    visual = move.payload["presentation"]
    assert isinstance(visual, dict)
    for value in (None, "2026-10-25T01:30:00", "2026-10-25T02:30:00+01:00", 1792891800):
        bad = move.model_copy(update={
            "event_id": "invalid-revision",
            "payload": {**move.payload, "presentation": {**visual, "timer_revision": value}},
        })
        try:
            _ = await bus.ingest(bad)
        except ValidationError as exc:
            assert any("presentation" in error["loc"] for error in exc.errors())
        else:
            raise AssertionError("invalid timer accepted")
        assert await PlatformEventLog.get(bad.event_id) is None
    print("OK missing, naive, non-UTC and numeric timer revisions rejected before journal insert")
    assert await recipients(start) == await recipients(move) == set()
    both = {"owner", "reader"}
    assert await recipients(cancel) == both
    assert saved.deep_link
    # Формирование запоздалого переноса после отмены не делает старую ревизию новой.
    delayed = meeting_reminder(saved, saved.deep_link, moved=True)
    await notify_users(sorted(both), delayed, company_id=COMPANY, event_id="late")
    late = await bus.get_event("late")
    assert await recipients(late) == set()
    # Отмена может прийти раньше переноса с той же ревизией только одному участнику.
    notice = personal_notification(cancel)
    assert notice and notice.presentation and notice.presentation.timer_revision
    changed = saved.model_copy(
        update={
            "updated_at": notice.presentation.timer_revision + timedelta(microseconds=1),
        }
    )
    await notify_users(["owner"], finish_reminder(changed), company_id=COMPANY, event_id="removed")
    removed = await bus.get_event("removed")
    new = meeting_reminder(changed, saved.deep_link, moved=True)
    await notify_users(sorted(both), new, company_id=COMPANY, event_id="moved")
    moved = await bus.get_event("moved")
    assert await recipients(removed) == {"owner"}
    assert await recipients(moved) == {"reader"}
    assert await recipients(cancel) == set()
    await notify_users(sorted(both), delayed, company_id="other", event_id="other-company")
    other = await bus.get_event("other-company")
    assert await recipients(other) == both
    await notify_users(
        sorted(both),
        delayed.model_copy(update={"service": "sync"}),
        company_id=COMPANY,
        event_id="other-service",
    )
    service = await bus.get_event("other-service")
    assert await recipients(service) == both
    assert await recipients(late) == set()
    await check_group(url, 8)
    await verify_transports(
        url,
        [*history, late, removed, moved, other, service],
        visible={
            "owner": [*history, removed, other, service],
            "reader": [*history, moved, other, service],
        },
    )
    print(
        "OK delayed move suppressed, cancel wins ties, new revision +1us, recipients, companies and services isolated"
    )


async def verify_reschedule(
    calendar: CalendarService,
    bus: RealtimeBusService,
    saved: CalendarEvent,
    initial: PushMessage,
) -> list[PlatformEvent]:
    changes: list[PlatformEvent] = []
    moved = saved.model_copy(
        update={
            "updated_at": utcnow(),
            "start_at": saved.start_at + timedelta(minutes=7),
            "end_at": saved.end_at + timedelta(minutes=7),
        }
    )
    await CalendarEvent.merge_by_event_id(moved)
    stored = await CalendarEvent.by_event_id(COMPANY, saved.event_id)
    assert stored and stored.updated_at == moved.updated_at
    assert (
        saved.deep_link and await calendar.send_sync_meeting_reminder(saved, saved.deep_link) == 0
    )
    for previous, current in ((saved, stored), (stored, None)):
        notice = meeting_change(previous, current, utcnow())
        assert notice and notice.presentation
        if current is None:
            assert await CalendarEvent.delete_by_company_and_event(
                company_id=COMPANY, event_id=saved.event_id
            )
        _ = await asyncio.gather(
            *(calendar.send_sync_meeting_reminder_change(previous, current, notice) for _ in range(8))
        )
        key = calendar_notification_id(stored, "cancel" if current is None else "change")
        published = await bus.get_event(key)
        changes.append(published)
        data = published.payload
        assert (
            isinstance(data, dict)
            and published.delivery
            and published.delivery.user_ids == ["owner", "reader"]
        )
        parsed = Notification.model_validate({**data, "type": data["kind"]})
        assert parsed.presentation
        push = PushMessage.from_notification(key, parsed, company_id=COMPANY, recipient_id="owner")
        assert push.timer_thread() == initial.timer_thread()
        verify_timer_packets(push, stored, ended=current is None)
        if current is None:
            assert parsed.presentation.end_timer and not parsed.data and not parsed.action_url
            assert (
                saved.title not in published.ws_frame_json()
                and saved.deep_link not in published.ws_frame_json()
            )
        else:
            assert parsed.presentation.countdown_until == moved.start_at
    assert (
        await PlatformEventLog.objects.filter(company_id=COMPANY, type=changes[0].type).count() == 3
    )
    print(
        "OK Android, APNs and ActivityKit revisions for start, move, cancel with 8 concurrent attempts each: 3 facts, stable timer, private details removed"
    )
    return changes


if __name__ == "__main__":
    asyncio.run(exercise(sys.argv[1] == "exercise"))
