"""Postgres round trip using only a session-local table and the release migration SQL."""

import json
from importlib import import_module

import pytest
from oxyde.migrations import MigrationContext

from core.config import get_settings
from core.db.postgres_service_databases import open_postgres_connection
from core.types import JsonObject, parse_json_object


@pytest.mark.asyncio
async def test_note_migrations_preserve_drafts_and_only_convert_known_failures() -> None:
    url = get_settings().database.networkle_url
    assert url
    db = await open_postgres_connection(url, command_timeout=10)
    provenance = import_module("migrations.networkle.0013_attachment_import")
    codes = import_module("migrations.networkle.0014_analysis_error_codes")
    english = "The model reached its output limit. Increase the output limit or request fewer types."
    russian = "Ответ превысил лимит модели. Увеличьте лимит ответа или выберите меньше типов для извлечения."
    values = [
        english, russian, english + " other", {"code": "output_record", "task_id": "new"},
        {"code": "output_limit", "task_id": "new", "language": "en"}, english,
    ]
    draft = {"entities": [{"name": "demo"}]}
    originals = [{"ai_analysis_last_error": value, "ai_analysis_draft": draft} for value in values]

    async def read() -> list[JsonObject]:
        rows = await db.fetch("SELECT attributes::text AS attrs FROM networkle_entities ORDER BY id")
        return [parse_json_object(str(row["attrs"]), "note.attributes") for row in rows]

    try:
        _ = await db.execute("""
            SET search_path = pg_temp;
            CREATE TEMP TABLE networkle_entities(id int PRIMARY KEY, entity_type text, attributes jsonb);
        """)
        for idx, attrs in enumerate(originals):
            _ = await db.execute("INSERT INTO networkle_entities VALUES ($1, $2, $3::jsonb)",
                                 idx, "note" if idx < len(values) - 1 else "task", json.dumps(attrs))
        upgrade = MigrationContext(dialect="postgres")
        provenance.upgrade(upgrade)
        codes.upgrade(upgrade)
        codes.upgrade(upgrade)
        for sql in upgrade._sql_statements:
            _ = await db.execute(sql)
        assert await db.fetchval("SELECT bool_and(attachment_import = '{}'::jsonb) FROM networkle_entities")
        converted = await read()
        assert converted[:2] == [
            {"ai_analysis_last_error": {"code": "output_limit", "language": language}, "ai_analysis_draft": draft}
            for language in ("en", "ru")
        ]
        assert converted[2:] == originals[2:]
        downgrade = MigrationContext(dialect="postgres")
        codes.downgrade(downgrade)
        provenance.downgrade(downgrade)
        for sql in downgrade._sql_statements:
            _ = await db.execute(sql)
        assert await read() == originals
    finally:
        await db.close()
