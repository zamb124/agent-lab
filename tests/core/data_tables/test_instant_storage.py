"""Настоящий файл SQLite, переход версии, порядок и ключи страниц DataTable."""

import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from core.data_tables.models import DataTableColumnSpec
from core.data_tables.sqlite_format import (
    create_user_table,
    initialize_platform_schema,
    insert_rows,
    open_sqlite,
    page_rows_by_sort_then_row_id,
    read_schema_snapshot_by_table_name_asc,
)
from core.db.sqlite_rows import sqlite_cell, sqlite_fetchall


def initialize(connection: sqlite3.Connection) -> None:
    initialize_platform_schema(connection, scope="office_document", flow_id=None, session_id=None)


class TestInstantStorage(unittest.TestCase):
    def test_migrate_or_rollback(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "v1.sqlite"
            db = open_sqlite(path)
            self.addCleanup(db.close)
            initialize(db)
            create_user_table(
                db,
                table_name="events",
                columns=[DataTableColumnSpec(name="moment", column_type="datetime")],
            )
            _ = db.execute("UPDATE _platform_meta SET value='1' WHERE key='schema_version'")
            stamp = "2026-10-25T00:30:00+00:00"
            _ = db.executemany(
                "INSERT INTO events(created_at,updated_at,moment) VALUES(?,?,?)",
                [(stamp, stamp, "2026-10-25T02:30:00.123456+02:00")] * 512
                + [(stamp, stamp, "2026-10-25T02:30:00")],
            )
            with self.assertRaises(ValueError):
                initialize(db)
            self.assertEqual(read_schema_snapshot_by_table_name_asc(db).schema_version, 1)
            self.assertEqual(
                db.execute("SELECT created_at FROM events WHERE row_id=1").fetchone()[0], stamp
            )
            _ = db.execute(
                "UPDATE events SET moment='2026-10-25T02:30:00.123456+01:00' WHERE row_id=513"
            )
            initialize(db)
            db.close()
            reopened = open_sqlite(path)
            self.addCleanup(reopened.close)
            initialize(reopened)
            self.assertEqual(reopened.total_changes, 0)
            self.assertEqual(read_schema_snapshot_by_table_name_asc(reopened).schema_version, 2)
            moments = sqlite_fetchall(
                reopened.execute("SELECT DISTINCT moment FROM events ORDER BY moment")
            )
            self.assertEqual(
                [sqlite_cell(row, "moment") for row in moments],
                ["2026-10-25T00:30:00.123456Z", "2026-10-25T01:30:00.123456Z"],
            )

    def test_order_and_filters(self) -> None:
        with TemporaryDirectory() as directory:
            db = open_sqlite(Path(directory) / "current.sqlite")
            self.addCleanup(db.close)
            initialize(db)
            create_user_table(
                db,
                table_name="events",
                columns=[DataTableColumnSpec(name="moment", column_type="datetime")],
            )
            _ = insert_rows(
                db,
                table_name="events",
                rows=[
                    {"moment": "2026-12-19T18:25:00.000001Z"},
                    {"moment": None},
                    {"moment": "2026-12-20T00:10:00+05:45"},
                    {"moment": "2026-12-19T18:25:00Z"},
                    {"moment": None},
                ],
            )
            with self.assertRaises(ValueError):
                _ = insert_rows(db, table_name="events", rows=[{"moment": "2026-12-19T18:25:00"}])
            match = page_rows_by_sort_then_row_id(
                db,
                table_name="events",
                limit=5,
                filter_column="moment",
                filter_value="2026-12-19T19:25:00+01:00",
            )
            self.assertEqual([item.row_id for item in match.items], [3, 4])

            def read(direction: Literal["asc", "desc"]) -> list[int]:
                cursor: str | None = None
                keys: list[int] = []
                for _ in range(5):
                    page = page_rows_by_sort_then_row_id(
                        db,
                        table_name="events",
                        limit=1,
                        sort_column="moment",
                        sort_dir=direction,
                        cursor=cursor,
                    )
                    self.assertEqual(len(page.items), 1)
                    keys.append(page.items[0].row_id)
                    cursor = page.next_cursor
                    self.assertEqual(cursor is not None, len(keys) < 5)
                return keys

            self.assertEqual(read("asc"), [2, 5, 3, 4, 1])
            self.assertEqual(read("desc"), [1, 3, 4, 2, 5])
