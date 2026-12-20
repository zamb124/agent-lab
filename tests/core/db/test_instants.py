"""Контракт текущих моделей и границ. Проверка реальной схемы и переноса — rehearse.py."""

import unittest
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, TypeAdapter, ValidationError

from apps.flows.src.flow_ui.action import validate_field_value
from apps.flows.src.models.session_config import SessionListPayload
from apps.search.crawl.publication_date import publication_date
from core.api.calendar import CalendarUpsertRequest
from core.calendar.reminders import (
    REMINDER_IMAGE_META,
    SYNC_MEETING_FLAG_META,
    calendar_notification_id,
    meeting_change,
    meeting_reminder,
)
from core.db.instant_reconciliation import TimeEvidence
from core.errors.boundary import PlatformConflictError
from core.mail.imip import calendar_upsert_payload_from_imip
from core.models.calendar_models import (
    CalendarEvent,
    CalendarEventSource,
    CalendarEventUpsertPayload,
)
from core.push.message import PushMessage
from core.push.presentation import PushPresentation
from core.ui_document.document import FlowUIDateTimeInput
from core.utils.ical_time import ical_instant
from core.utils.time import (
    Instant,
    UTCInput,
    day_start,
    format_instant,
    parse_instant,
    resolve_local,
)
from core.websocket.publisher import Notification, NotificationType
from core.worktracker.requests import WorkItemUpdateRequest
from scripts.gates.backend.instants import violations
from tests.fixtures.calendar_days import CALENDAR_DAYS

FOLD = "2026-10-25T02:30:00.123456"
FIRST = FOLD + "+02:00"
SECOND = FOLD + "+01:00"
ZONE = "Europe/Berlin"


@dataclass(frozen=True)
class LocalMinute:
    zone: str
    minute: str
    instants: list[str]


@dataclass(frozen=True)
class WireExamples:
    valid: list[tuple[str, str]]
    invalid: list[str]


class TestInstants(unittest.TestCase):
    def test_shared_day_start(self) -> None:
        for case in CALENDAR_DAYS:
            with self.subTest(day=case.day, zone=case.zone):
                if case.start is None:
                    with self.assertRaises(ValueError):
                        _ = day_start(case.day, case.zone)
                else:
                    self.assertEqual(format_instant(day_start(case.day, case.zone)), case.start)
                    payload = dict(
                        title="Holiday", timezone=case.zone, all_day=True,
                        start_at=case.start, end_at=case.end, zone_offsets_seconds=case.offsets,
                    )
                    request = CalendarUpsertRequest.model_validate(payload)
                    # В Гаване прибавление часа снова даёт полночь, но день уже начался.
                    for field, value in (("start_at", request.start_at), ("end_at", request.end_at)):
                        with self.assertRaises(ValidationError):
                            _ = CalendarUpsertRequest.model_validate(
                                {**payload, field: format_instant(value + timedelta(hours=1))}
                            )
                with self.assertRaises(ValueError):
                    _ = resolve_local(datetime.combine(case.day, datetime.min.time()), case.zone)

    def test_calendar_compares_both_offsets_before_saving(self) -> None:
        event = dict(
            title="Meeting", timezone=ZONE,
            start_at="2026-10-25T00:30:00Z", end_at="2026-10-25T01:30:00Z",
        )
        valid = CalendarUpsertRequest.model_validate({**event, "zone_offsets_seconds": [7200, 3600]})
        self.assertEqual(valid.end_at - valid.start_at, timedelta(hours=1))
        for offsets in ([7200, 7200], [3600, 3600]):
            with self.assertRaises(PlatformConflictError) as error:
                _ = CalendarUpsertRequest.model_validate({**event, "zone_offsets_seconds": offsets})
            self.assertEqual(error.exception.error_code, "calendar_timezone_conflict")
        for invalid in ([7200], [7200, 86400], ["7200", 3600]):
            with self.assertRaises(ValidationError):
                _ = CalendarUpsertRequest.model_validate({**event, "zone_offsets_seconds": invalid})

    def test_shared_wire(self) -> None:
        path = Path(__file__).parents[2] / "fixtures/instant_wire.json"
        examples = TypeAdapter(WireExamples).validate_json(path.read_bytes())
        external, ui = TypeAdapter(Instant), TypeAdapter(UTCInput)
        for wire, expected in examples.valid:
            with self.subTest(wire=wire):
                value = external.validate_python(wire)
                self.assertEqual(format_instant(value), expected)
                self.assertEqual(ui.validate_json(external.dump_json(value)), value)
                if wire.endswith(("Z", "+00:00")):
                    self.assertEqual(ui.validate_python(wire), value)
                else:
                    with self.assertRaises(ValidationError):
                        _ = ui.validate_python(wire)
        for wire in examples.invalid:
            for adapter in (external, ui):
                with self.subTest(wire=wire), self.assertRaises(ValidationError):
                    _ = adapter.validate_python(wire)

    def test_contract(self) -> None:
        adapter = TypeAdapter(Instant)
        for value in (
            False,
            True,
            0,
            1.5,
            None,
            datetime(2026, 10, 25, 2, 30),
        ):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                _ = adapter.validate_python(value)
        for wire in ('"1700000000"', "1700000000", "false", '""', "null"):
            with self.subTest(wire=wire), self.assertRaises(ValidationError):
                _ = adapter.validate_json(wire)
        self.assertIsNone(TypeAdapter(Instant | None).validate_json("null"))
        self.assertEqual(
            adapter.dump_json(adapter.validate_python(FIRST)), b'"2026-10-25T00:30:00.123456Z"'
        )

    def _meeting(self) -> CalendarEvent:
        payload = dict(timezone=ZONE, title="Meeting", start_at=FIRST, end_at=SECOND)
        return CalendarEvent.model_validate(
            {
                **payload,
                "event_id": "one",
                "company_id": "company",
                "source_id": "source",
                "source": CalendarEventSource.PLATFORM,
                "kind": "meeting",
            }
        )

    def test_notification_identity_is_a_versioned_company_fact(self) -> None:
        event = self._meeting()
        event.updated_at = datetime.fromisoformat(FIRST)
        key = calendar_notification_id(event, "start")
        same = event.model_copy(update={"updated_at": event.updated_at.astimezone(ZoneInfo(ZONE))})
        self.assertEqual(calendar_notification_id(same, "start"), key)
        self.assertEqual(calendar_notification_id(CalendarEvent.model_validate_json(event.model_dump_json()), "start"), key)
        variants = [
            calendar_notification_id(event, "invite"),
            calendar_notification_id(event, "remove"),
            calendar_notification_id(event, "change"),
            calendar_notification_id(event, "cancel"),
            calendar_notification_id(event.model_copy(update={"company_id": "elsewhere"}), "start"),
            calendar_notification_id(event.model_copy(update={"event_id": "two"}), "start"),
            calendar_notification_id(
                event.model_copy(update={"updated_at": event.updated_at.replace(microsecond=123457)}), "start",
            ),
        ]
        self.assertEqual(len({key, *variants}), 1 + len(variants))

    def test_calendar_model(self) -> None:
        payload = dict(timezone=ZONE, title="Meeting", start_at=FIRST, end_at=SECOND)
        event = self._meeting()
        self.assertIs(event.start_at.tzinfo, UTC)
        self.assertEqual((event.end_at - event.start_at).total_seconds(), 3600)
        self.assertEqual(event.model_dump(mode="json")["end_at"], "2026-10-25T01:30:00.123456Z")
        with self.assertRaises(ValueError):
            event.start_at = datetime(2026, 10, 25, 2, 30)
        event.start_at = datetime(2026, 10, 25, 2, 30, 0, 123456, tzinfo=ZoneInfo(ZONE), fold=1)
        self.assertEqual(event.start_at, event.end_at)
        self.assertIs(event.start_at.tzinfo, UTC)
        for changes in ({"start_at": FOLD}, {"timezone": "invalid/zone"}, {"end_at": 1700000000}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                _ = CalendarEventUpsertPayload.model_validate({**payload, **changes})
        with self.assertRaises(ValidationError):
            _ = CalendarEventUpsertPayload.model_validate(
                {"title": "Meeting", "start_at": FIRST, "end_at": SECOND}
            )

    def test_reminder_image_cannot_mask_an_invalid_deadline(self) -> None:
        event = self._meeting()
        cover = "https://linnex.io/static/core/pwa/icons/icon-192x192.png"
        for image in (cover, "https://example.com/private.png"):
            with self.subTest(image=image):
                event.metadata[REMINDER_IMAGE_META] = image
                visual = meeting_reminder(event, "/calendar/").presentation
                assert visual
                self.assertEqual(visual.image_url, cover if image == cover else None)
                self.assertEqual(visual.countdown_until, event.start_at)
                broken = event.model_copy(update={"start_at": datetime(2026, 10, 25, 2, 30)})
                with self.assertRaises(ValidationError) as exc:
                    _ = meeting_reminder(broken, "/calendar/")
                self.assertEqual([error["loc"] for error in exc.exception.errors()], [("countdown_until",)])

    def test_reminder_receipt_and_cancellation(self) -> None:
        event = self._meeting()
        now = parse_instant("2026-10-24T23:00:00Z")
        event.metadata[SYNC_MEETING_FLAG_META] = "1"
        self.assertIsNone(meeting_change(event, None, now))
        for value in ("", "true", FOLD, FOLD + "-00:00", 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _ = CalendarEvent.model_validate({**event.model_dump(), "sync_join_reminder_sent_at": value})
        with self.assertRaises(ValidationError):
            _ = CalendarEventUpsertPayload.model_validate({
                "title": "Meeting", "start_at": FIRST, "end_at": SECOND, "timezone": ZONE,
                "metadata": {"sync_join_reminder_sent_at": format_instant(now)},
            })
        event.sync_join_reminder_sent_at = now
        original = meeting_reminder(event, "/calendar/")
        cancelled = meeting_change(event, None, now)
        assert cancelled and cancelled.presentation and original.presentation
        self.assertTrue(cancelled.presentation.end_timer)
        self.assertEqual(cancelled.presentation.timer_id, original.presentation.timer_id)
        self.assertIsNone(cancelled.presentation.countdown_until)
        self.assertIsNone(cancelled.action_url)
        self.assertEqual(cancelled.data, {})
        self.assertNotIn(event.title, cancelled.model_dump_json())

    def test_local_rules(self) -> None:
        path = Path(__file__).parents[2] / "fixtures/local_minutes.json"
        samples = TypeAdapter(list[LocalMinute]).validate_json(path.read_bytes())
        block = FlowUIDateTimeInput(block_id="when", field="moment")
        for sample in samples:
            minute, zone, instants = sample.minute, sample.zone, sample.instants
            with self.subTest(zone=zone, minute=minute):
                local = datetime.fromisoformat(minute)
                if len(instants) == 1:
                    self.assertEqual(format_instant(resolve_local(local, zone)), instants[0])
                else:
                    with self.assertRaises(ValueError):
                        _ = resolve_local(local, zone)
                for fold, wire in enumerate(instants):
                    self.assertEqual(validate_field_value(block, wire), wire)
                    restored = parse_instant(wire).astimezone(ZoneInfo(zone))
                    self.assertEqual(restored.strftime("%Y-%m-%dT%H:%M"), minute)
                    self.assertEqual(restored.fold, fold)
        with self.assertRaises(ValueError):
            _ = resolve_local(datetime(1, 1, 1), "Asia/Kathmandu")
        for zone in ("Mars/Base", "+01:00", ""):
            with self.subTest(zone=zone), self.assertRaises(ValidationError):
                _ = TimeEvidence(zone=zone, instant=parse_instant(FIRST), source="event")

    def test_ical_mail(self) -> None:
        event = calendar_upsert_payload_from_imip(
            "UID:a\r\nSUMMARY:Meeting\r\nDTSTART;TZID=Europe/Berlin:20260329T013000\r\n"
            + "DTEND;TZID=Europe/Berlin:20260329T033000\r\n",
            attendee_email="a@example.org",
            mailbox_binding_id="mail",
        )
        self.assertEqual(event.timezone, ZONE)
        self.assertEqual((event.end_at - event.start_at).total_seconds(), 3600)
        self.assertEqual(event.start_at, ical_instant("DTSTART", "20260329T003000Z"))
        for name, value in (
            ("DTSTART", "20260329T003000"),
            ("DTSTART;TZID=Europe/Berlin", "20260329T003000Z"),
            ("DTSTART;TZID=Europe/Berlin", "20261025T023000"),
            ("DTSTART;TZID=Europe/Berlin", "20260329T023000"),
        ):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                _ = ical_instant(name, value)

    def test_ui_requires_utc_before_normalization(self) -> None:
        utc = "2026-10-25T00:30:00.123456Z"
        requests: tuple[tuple[type[BaseModel], str, dict[str, str]], ...] = (
            (CalendarUpsertRequest, "start_at", dict(title="Meeting", timezone=ZONE, end_at=format_instant(SECOND))),
            (WorkItemUpdateRequest, "due_date", {}),
            (SessionListPayload, "date_from", {}),
        )
        for model, field, extra in requests:
            for value in (utc, "2026-10-25T00:30:00.123456+00:00"):
                with self.subTest(model=model, value=value):
                    item = model.model_validate({field: value, **extra})
                    self.assertEqual(item.model_dump(mode="json")[field], utc)
            for value in (FIRST, SECOND, FOLD, FOLD + "-00:00", 123456789):
                with self.subTest(model=model, value=value), self.assertRaises(ValidationError):
                    _ = model.model_validate({field: value, **extra})

    def test_flow_ui(self) -> None:
        block = FlowUIDateTimeInput(block_id="when", field="moment")
        utc = "2026-10-25T00:30:00.123456Z"
        self.assertEqual(validate_field_value(block, utc), utc)
        for value in (FIRST, SECOND, FOLD, 0, False, "2026-10-25", "1700000000"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _ = validate_field_value(block, value)

    def test_wire_contract_reaches_push_and_clock_boundaries(self) -> None:
        for value in (FIRST, FOLD, 1700000000, "1700000000", FOLD + "-00:00"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                _ = PushPresentation.model_validate({"countdown_until": value})
        start = parse_instant("2026-10-25T02:30:00.999999+02:00")
        deadline = parse_instant(SECOND)
        notice = Notification(
            type=NotificationType.CALENDAR_SYNC_MEETING_REMINDER,
            title="Meeting",
            message="Meeting",
            service="calendar",
            presentation=PushPresentation(timer_id="one", timer_revision=start, countdown_until=deadline),
            created_at=start,
        )
        decoded = Notification.model_validate_json(notice.model_dump_json())
        self.assertEqual(decoded, notice)
        push = PushMessage.from_notification("notice", decoded, company_id="a", recipient_id="user")
        created_sec = int(datetime(2026, 10, 25, 0, 30, tzinfo=UTC).timestamp())
        expires = created_sec + 3600
        self.assertEqual(push.created_at, start)
        self.assertEqual(push.timer_version(), 2 * (created_sec * 1_000_000 + 999_999))
        self.assertEqual(push.expires_at, expires)
        self.assertEqual(push.apns_payload()["countdown"], str(expires))
        self.assertEqual(push.presentation_fields()["countdown"], str(expires))
        self.assertEqual(
            push.activity_payload(expires - 1),
            {
                "aps": {
                    "event": "update",
                    "timestamp": created_sec,
                    "stale-date": expires,
                    "content-state": {"deadlineUnix": expires, "timerVersion": push.timer_version()},
                }
            },
        )
        self.assertIsNone(push.activity_payload(expires))
        self.assertIsNone(push.activity_payload(expires + 1))

    def test_dates_and_timeline_are_distinct(self) -> None:
        self.assertEqual(publication_date("2026-12-20T00:10:00+05:45"), date(2026, 12, 20))
        self.assertEqual(publication_date("2026-12-20"), date(2026, 12, 20))
        for value in ("2026-12-20T00:10:00", "2026-02-29", "2026-12-20 junk"):
            self.assertIsNone(publication_date(value))

    def test_gate_rejects_independent_bypasses(self) -> None:
        path = Path("apps/example.py")
        for source in (
            "from datetime import datetime as Moment\nMoment.now()",
            "import datetime as dt\ndt.datetime.utcnow()",
            "datetime.now()",
            "datetime.now(UTC)",
            "datetime.utcnow()",
            "from datetime import datetime as DT\nDT(2026, 1, 1)",
            "import datetime as dt\ndt.datetime(2026, 1, 1, tzinfo=None)",
            "datetime.fromisoformat(value)",
            "date.today()",
            "value.replace(tzinfo=None)",
            "value.replace(tzinfo=UTC)",
            "value.astimezone()",
            "value.astimezone (None)",
            "value.astimezone(tz=None)",
            "datetime.combine(day, clock)",
            "datetime.combine(day, clock, tzinfo=None)",
            "datetime.fromtimestamp(1, tz=None)",
            "from datetime import datetime as DT\nDT.fromtimestamp(1, None)",
            "datetime.fromtimestamp(1)",
            "date.fromisoformat(day)",
            "from datetime import date as Day\nDay.fromisoformat(day)",
            "class Event:\n    at: datetime | None = None",
            "from pydantic import AwareDatetime",
            "from core.utils.time import Instant as Wide\nclass EditRequest:\n    at: Wide",
            "class EditRequest:\n    at: InstantText | None",
        ):
            with self.subTest(source=source):
                self.assertEqual(len(violations(path, source)), 1)
        self.assertEqual(
            len(violations(Path("apps/api/example.py"), "def call(at: datetime): pass")), 1
        )
        self.assertEqual(
            len(violations(Path("apps/api/example.py"), "def call(at: Instant): pass")), 1
        )
        for legal in ("value.astimezone(zone)", "datetime.fromtimestamp(ts, UTC)",
                      "datetime.combine(day, clock, tzinfo=UTC)", "parse_calendar_day(day)"):
            with self.subTest(source=legal):
                self.assertEqual(violations(path, legal), [])
        self.assertEqual(violations(path, "class EditRequest:\n    at: UTCInput"), [])
        self.assertEqual(violations(path, "class Event:\n    at: datetime = instant_field()"), [])
