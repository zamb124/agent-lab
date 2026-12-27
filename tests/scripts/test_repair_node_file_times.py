"""Only the authoritative file owner and instant can authorize an offset correction."""

import json

import pytest

from core.config import get_settings
from core.db.postgres_service_databases import open_postgres_connection
from deploy.scripts.repair_node_file_times import repair


async def test_offset_repair_checks_source_preserves_metadata_and_is_idempotent() -> None:
    url = get_settings().database.shared_url
    assert url is not None
    conn = await open_postgres_connection(url, command_timeout=30)
    try:
        _ = await conn.execute("""
            CREATE TEMP TABLE nodes(company_id text, node_id text, files jsonb, source text);
            CREATE TEMP TABLE files(company_id text, file_id text, created_at timestamptz);
            INSERT INTO files VALUES ('another','a','2026-10-30T12:15:18.123456Z');
        """)
        source = {"file_id": "a", "file_size": 0, "original_name": "a.txt", "content_type": "text/plain"}
        stamp = "2026-10-30T12:15:18.123456"
        current = {**source, "created_at": stamp + "Z"}
        original = json.dumps([current, {**source, "created_at": stamp}])
        _ = await conn.execute("INSERT INTO nodes VALUES ('test','node',$1::jsonb,'file')", original)
        with pytest.raises(ValueError, match="mismatch"):
            _ = await repair(conn, conn, apply=True)
        _ = await conn.execute("UPDATE files SET company_id='test'")
        assert await repair(conn, conn, apply=False) == {"test"}
        assert await repair(conn, conn, apply=True) == {"test"}
        assert await repair(conn, conn, apply=True) == set()
        assert await conn.fetchval("SELECT files=$1::jsonb FROM nodes", json.dumps([current, current]))
    finally:
        await conn.close()
