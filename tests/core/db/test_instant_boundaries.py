"""Фактические форматы документов, команд и контрактов времени без тестовых двойников."""

import subprocess
import sys
import unittest
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from docx import Document
from openpyxl import Workbook

from apps.flows.src.flow_ui.action import validate_flow_ui_action
from apps.flows.src.models import CronTriggerConfig
from apps.flows.src.triggers.handlers.cron import cron_trigger_payload
from apps.geo.models.api import GeoCursorItem
from apps.networkle.models.api import DailySummaryRequest, EntityUpdate
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.services.entity_service import EntityService
from apps.search.models.contracts import CrawlStructuralSignals
from apps.stock.models.api import StockScanLotPayload
from core.clients.networkle_models import NetworkleListNotesArgs
from core.data_tables.import_tabular import parse_tabular_bytes
from core.files.docx_template import DocxTemplateContextError, render_docx_template_bytes
from core.ui_document.document import FlowUIDocument
from core.ui_document.protocol import FlowUIActionMessage
from core.utils.time import parse_calendar_day, parse_calendar_instant, parse_instant


class TestInstantBoundaries(unittest.TestCase):
    def test_calendar_day_contracts_before_coercion(self) -> None:
        for model, field in (
            (CrawlStructuralSignals, "date_published"),
            (EntityUpdate, "note_date"),
            (DailySummaryRequest, "date"),
            (NetworkleListNotesArgs, "date_from"),
        ):
            valid = model.model_validate({field: "2028-02-29"})
            self.assertEqual(valid.model_dump(mode="json")[field], "2028-02-29")
            for bad in (0, "20280229", "2026-02-29", "2028-02-29T00:00:00Z", "2028-02-29T00:00:00"):
                with self.subTest(model=model.__name__, value=bad), self.assertRaises(ValueError):
                    _ = model.model_validate({field: bad})

    def test_scan_lot_and_nested_scan_context_reject_implicit_time(self) -> None:
        for field in ("context", "lot"):
            for expiry in ("2028-02-29", "2028-02-29T00:00:00Z", "2028-02-29T00:00:00", 0):
                context: dict[str, object] = {"flow": "receive"}
                data: dict[str, object] = {"warehouse_id": "qa", "context": context}
                target = context if field == "context" else data
                target["expiration_date"] = expiry
                with self.subTest(field=field, expiry=expiry):
                    if expiry == "2028-02-29":
                        payload = StockScanLotPayload.model_validate(data)
                        actual = payload.context.expiration_date if field == "context" else payload.expiration_date
                        self.assertEqual(actual, date(2028, 2, 29))
                    else:
                        with self.assertRaises(ValueError):
                            _ = StockScanLotPayload.model_validate(data)

    def test_networkle_calendar_days_and_utc_filters(self) -> None:
        day = date(2028, 2, 29)
        self.assertIs(parse_calendar_day(day), day)
        self.assertEqual(parse_calendar_day("2028-02-29"), day)
        with self.assertRaises(ValueError):
            _ = parse_calendar_day(parse_instant("2028-02-29T00:00:00Z"))
        validate = EntityService.validate_filter_value_type
        validate("date", "$eq", "2028-02-29")
        validate("datetime", "$in", ["2028-02-29T00:00:00.000001Z"])
        for invalid in ("20280229", "2028-W09-2", "2026-02-29", "2028-02-29T00:00:00Z", "2028-02-29 junk"):
            with self.subTest(day=invalid), self.assertRaises(ValueError):
                validate("date", "$in", ["2028-02-29", invalid])
        for invalid in ("2028-02-29", "2028-02-29T01:00:00", "2028-02-29T01:00:00+01:00"):
            with self.subTest(stamp=invalid), self.assertRaises(ValueError):
                validate("datetime", "$eq", invalid)

    def test_networkle_latest_note_is_an_instant(self) -> None:
        def note(key: str, at: str) -> NetworkleEntity:
            return NetworkleEntity(
                entity_id=key,
                company_id="qa",
                user_id="owner",
                entity_type="note",
                name="Note",
                updated_at=parse_instant(at),
            )

        first = note("a", "2026-10-25T01:30:00Z")
        later = note("b", "2026-10-25T02:30:00.000001+01:00")
        latest = {"notes_count": 2, "max_updated_at": "2026-10-25T01:30:00.000001Z"}
        self.assertEqual(EntityService.build_note_source_version([first, later]), latest)
        self.assertEqual(EntityService.build_note_source_version([later, first]), latest)
        self.assertEqual(
            EntityService.build_note_source_version([]),
            {"notes_count": 0, "max_updated_at": None},
        )

    def test_calendar_action(self) -> None:
        document = FlowUIDocument.model_validate(
            {
                "start_page_id": "main",
                "pages": [
                    {
                        "page_id": "main",
                        "blocks": [
                            {
                                "type": "date_input",
                                "block_id": "day",
                                "field": "day",
                                "required": True,
                            },
                            {"type": "datetime_input", "block_id": "due", "field": "due"},
                        ],
                    }
                ],
            }
        )

        def action(day: str, due: str) -> FlowUIActionMessage:
            return FlowUIActionMessage(action="save", source="day", fields={"day": day, "due": due})

        stamp = "2026-10-25T01:30:59.123456"
        submitted = action("2028-02-29", stamp + "+00:00")
        result = validate_flow_ui_action(submitted, document, {})
        self.assertEqual(result.fields, {"day": "2028-02-29", "due": stamp + "Z"})
        self.assertIn(stamp + "Z", result.content)
        self.assertNotIn("+00:00", result.content)
        for day in ("2026-02-29", "20260202", "2026-W42-2", stamp + "Z"):
            with self.subTest(day=day), self.assertRaises(ValueError):
                _ = validate_flow_ui_action(action(day, stamp + "Z"), document, {})
        for bad in (stamp, stamp + "-00:00", stamp + "+01:00"):
            with self.subTest(due=bad), self.assertRaises(ValueError):
                _ = validate_flow_ui_action(action("2028-02-29", bad), document, {})

    def test_calendar_provider(self) -> None:
        local = "2026-10-25T02:30:00.123450"
        self.assertEqual(
            parse_calendar_instant(local, "Asia/Kathmandu"),
            parse_instant("2026-10-24T20:45:00.123450Z"),
        )
        for zone in (None, "Europe/Berlin"):
            with self.assertRaises(ValueError):
                _ = parse_calendar_instant(local, zone)
        for offset, hour in (("+02:00", "00"), ("+01:00", "01")):
            self.assertEqual(
                parse_calendar_instant(local + offset, "Europe/Berlin"),
                parse_instant(f"2026-10-25T{hour}:30:00.123450Z"),
            )
        with self.assertRaises(ValueError):
            _ = parse_calendar_instant("2026-03-29T02:30:00", "Europe/Berlin")

    def test_cron_fold(self) -> None:
        config = CronTriggerConfig(cron="30 2 * * *", timezone="Europe/Berlin")
        local = datetime(2026, 10, 25, 2, 30)
        for fold, hour in ((0, "00"), (1, "01")):
            tick = datetime(2026, 10, 25, 2, 30, tzinfo=ZoneInfo(config.timezone), fold=fold)
            payload = cron_trigger_payload(config=config, logical_tick_at=tick)
            self.assertEqual(payload["logical_tick_at"], f"2026-10-25T{hour}:30:00Z")
            self.assertEqual(payload["timezone"], config.timezone)
        with self.assertRaises(ValueError):
            _ = cron_trigger_payload(config=config, logical_tick_at=local)

    def test_geo_round_trip(self) -> None:
        row = GeoCursorItem.model_validate({
            "source": "osm",
            "region": "qa",
            "cursor": "one",
            "status": "ok",
            "rows_done": 1,
            "last_error": "",
            "updated_at": "2026-10-25T02:30:00.123450+01:00",
        })
        self.assertEqual(row.updated_at, parse_instant("2026-10-25T01:30:00.123450Z"))
        self.assertEqual(row.model_dump(mode="json")["updated_at"], "2026-10-25T01:30:00.123450Z")
        self.assertEqual(GeoCursorItem.model_validate_json(row.model_dump_json()), row)

    def test_docx(self) -> None:
        raw = BytesIO()
        doc = Document()
        _ = doc.add_paragraph("{{ at }}")
        doc.save(raw)
        for iso in (False, True):
            value = datetime(
                2026, 10, 25, 2, 30, 0, 123450, tzinfo=ZoneInfo("Europe/Berlin"), fold=1
            )
            data = render_docx_template_bytes(raw.getvalue(), {"at": value}, date_iso=iso)
            self.assertEqual(
                Document(BytesIO(data)).paragraphs[0].text, "2026-10-25T01:30:00.123450Z"
            )
            with self.assertRaises(DocxTemplateContextError):
                _ = render_docx_template_bytes(
                    raw.getvalue(), {"at": datetime(2026, 1, 1)}, date_iso=iso
                )

    def test_xlsx(self) -> None:
        def read(value: datetime | date | str, fmt: str) -> object:
            book = Workbook()
            sheet = book.active
            assert sheet is not None
            sheet["A1"] = "stamp"
            sheet["A2"] = value
            sheet["A2"].number_format = fmt
            raw = BytesIO()
            book.save(raw)
            book.close()
            _, rows = parse_tabular_bytes(raw.getvalue(), source_format="xlsx")
            return rows[0]["stamp"]

        self.assertEqual(read(date(2026, 10, 25), "yyyy-mm-dd"), "2026-10-25")
        utc = "2026-10-25T01:30:00.123450Z"
        self.assertEqual(read(utc, "@"), utc)
        for value, fmt in (
            (datetime(2026, 10, 25), "yyyy-mm-dd hh:mm"),
            (datetime(2026, 10, 25, 2, 30), "yyyy-mm-dd"),
        ):
            with self.assertRaisesRegex(ValueError, "A2"):
                _ = read(value, fmt)

    def test_js_and_ts_guard(self) -> None:
        gate = Path("scripts/gates/frontend/instants.sh").resolve()
        with TemporaryDirectory() as root:
            app = Path(root, "apps/sample/ui")
            core = Path(root, "core/frontend")
            app.mkdir(parents=True)
            core.mkdir(parents=True)
            for name in ("sdk", "desktop", "mobile", "scripts"):
                Path(root, name).mkdir()
            for ext in ("ts", "tsx", "js", "jsx", "mts", "cts", "mjs", "cjs", "html"):
                for directory, source in (
                    (app, "const value = new Date(\n input);"),
                    (app, "const value = Date['parse'](input);"),
                    (core, "const value = Date\n .parse(input);"),
                    (core, "const value = now.toISOString();"),
                    (Path(root, "mobile"), "const value = date.toISOString();"),
                    (Path(root, "sdk"), "const value = Date.parse(value);"),
                    (app, "a.updated_at.localeCompare(b.updated_at);"),
                    (core, "String(a.created_at).localeCompare(String(b.created_at));"),
                    (app, "const value = utcNow();"),
                ):
                    with self.subTest(ext=ext, source=source):
                        path = directory / f"sample.{ext}"
                        _ = path.write_text(source, encoding="utf-8")
                        outcome = subprocess.run(
                            # Keep cwd out of Popen so macOS uses posix_spawn in the gRPC worker.
                            ["/bin/bash", "-c", 'cd "$1" && exec /bin/bash "$2"', "instants", root, str(gate)],
                            close_fds=sys.platform != "darwin", capture_output=True, text=True,
                        )
                        self.assertEqual(
                            outcome.returncode, 0 if "utcNow" in source else 1, outcome.stderr
                        )
                        if outcome.returncode:
                            self.assertIn(path.name, outcome.stderr)
                        path.unlink()
