"""Only the authoritative file owner and instant can authorize an offset correction."""

import json

import pytest

from apps.flows.src.services.platform_assistant_skills import PLATFORM_ASSISTANT_SEED_SKILL_IDS
from core.config import get_settings
from core.db.postgres_service_databases import open_postgres_connection
from deploy.scripts.repair_flows_file_times import repair


async def test_offset_repair_checks_source_preserves_metadata_and_is_idempotent() -> None:
    url = get_settings().database.shared_url
    assert url is not None
    conn = await open_postgres_connection(url, command_timeout=30)
    try:
        _ = await conn.execute("""
            CREATE TEMP TABLE nodes(company_id text, node_id text, files jsonb, source text);
            CREATE TEMP TABLE agent_skills(company_id text, agent_skill_id text, "references" jsonb, assets jsonb);
            CREATE TEMP TABLE files(company_id text, file_id text, created_at timestamptz);
            INSERT INTO files VALUES ('another','a','2026-10-30T12:15:18.123456Z');
        """)
        source = {"file_id": "a", "file_size": 0, "original_name": "a.txt", "content_type": "text/plain"}
        stamp = "2026-10-30T12:15:18.123456"
        current = {**source, "created_at": stamp + "Z"}
        original = json.dumps([current, {**source, "created_at": stamp}])
        _ = await conn.execute("INSERT INTO nodes VALUES ('test','node',$1::jsonb,'file')", original)
        _ = await conn.execute("INSERT INTO agent_skills VALUES ('test','skill',$1::jsonb,$1::jsonb)", original)
        with pytest.raises(ValueError, match="mismatch"):
            _ = await repair(conn, conn, apply=True)
        _ = await conn.execute("UPDATE files SET company_id='test'")
        expired = {**source, "file_id": "expired", "is_public": True, "created_at": stamp}
        _ = await conn.execute(
            "INSERT INTO agent_skills VALUES ('test',$1,$2::jsonb,'[]')",
            next(iter(PLATFORM_ASSISTANT_SEED_SKILL_IDS)), json.dumps([expired]),
        )
        assert await repair(conn, conn, apply=False) == {"test"}
        assert await repair(conn, conn, apply=True) == {"test"}
        assert await repair(conn, conn, apply=True) == set()
        assert await conn.fetchval("SELECT files=$1::jsonb FROM nodes", json.dumps([current, current]))
        assert await conn.fetchval(
            'SELECT "references"=$1::jsonb AND assets=$1::jsonb FROM agent_skills WHERE agent_skill_id=$2', json.dumps([current, current]), "skill",
        )
    finally:
        await conn.close()
