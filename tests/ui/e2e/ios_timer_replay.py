"""Production Calendar and APNs projections decoded in two separate iOS Simulator processes."""

import json
import os
from datetime import timedelta
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from core.calendar.reminders import finish_reminder, meeting_reminder
from core.push.message import PushMessage
from core.types import JsonObject
from core.utils.time import epoch_seconds, utcnow
from tests.ui.e2e.native_delivery import timer_meeting


def write_packets(directory: Path) -> None:
    meeting = timer_meeting("calendar", "owner", "one", "/calendar/")
    now = epoch_seconds(utcnow())

    def save(name: str, packet: JsonObject) -> None:
        _ = (directory / f"{name}.json").write_text(json.dumps(packet))

    for name, step in (("start", 0), ("move", 1), ("cancel", 1), ("newer", 2),
                       ("company", 0), ("recipient", 0), ("service", 0)):
        current = meeting.model_copy(update={
            "updated_at": meeting.updated_at + timedelta(microseconds=step),
            "start_at": meeting.start_at + timedelta(minutes=step),
        })
        notice = (finish_reminder(current) if name == "cancel" else
                  meeting_reminder(current, "/calendar/", moved=step > 0))
        if name == "service":
            notice = notice.model_copy(update={"service": "sync"})
        message = PushMessage.from_notification(
            name, notice, company_id="two" if name == "company" else "one",
            recipient_id="reader" if name == "recipient" else "owner",
        )
        save(name, message.apns_payload())
        if name in {"move", "cancel"}:
            activity = message.activity_payload(now)
            assert activity
            save("activity-" + name, activity)


def main() -> None:
    simulator = os.environ["LINNEX_IOS_SIMULATOR"]
    with TemporaryDirectory() as path:
        directory = Path(path)
        write_packets(directory)
        executable = directory / "CheckTimer"
        _ = run([
            "xcrun", "--sdk", "iphonesimulator", "swiftc", "-target", "arm64-apple-ios17.0-simulator",
            "-parse-as-library", "-warnings-as-errors", "-o", executable,
            "mobile/ios/App/App/TimerSignal.swift", "mobile/ios/App/App/TimerLedger.swift",
            "mobile/ios/App/LiveTimer/TimerAttributes.swift",
            "mobile/scripts/CheckTimer.swift",
        ], check=True, timeout=300)
        for phase in ("start", "restart"):
            _ = run(["xcrun", "simctl", "spawn", simulator, executable, directory, phase], check=True, timeout=90)


if __name__ == "__main__":
    main()
