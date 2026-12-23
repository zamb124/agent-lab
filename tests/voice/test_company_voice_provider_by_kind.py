"""Shared company AI speech profile and atomic import of populated databases."""

import json
from importlib import import_module

import pytest

from core.ai.company_settings import (
    METADATA_KEY,
    CompanyAIProviders,
    CompanyVoiceOverride,
    decrypt_secret,
)
from core.config import get_settings
from core.db.postgres_service_databases import open_postgres_connection
from core.models.identity_models import Company


async def test_profile_rejects_stale_writes_and_preserves_metadata(unique_id: str) -> None:
    cid = f"speech-{unique_id}"
    first = Company(company_id=cid, name=cid, metadata={"theme": "dark"})
    await Company.set(first)
    other = await Company.get(cid)
    assert other
    initial = CompanyAIProviders(voice_stt=CompanyVoiceOverride(provider="inference", model="a"))
    await first.replace_ai_providers(initial.to_metadata_dict())
    with pytest.raises(ValueError, match="changed"):
        await other.replace_ai_providers({})
    stored = await Company.get(cid)
    assert stored and stored.metadata["theme"] == "dark"
    assert CompanyAIProviders.from_metadata(stored.metadata) == initial
    await stored.replace_ai_providers({})
    assert stored.metadata == {"theme": "dark"}


async def test_speech_transfer_is_atomic_and_seals_keys() -> None:
    migration = import_module("migrations.shared.0047_company_speech_profiles")
    url = get_settings().database.shared_url
    assert url
    db = await open_postgres_connection(url, command_timeout=10)
    try:
        await db.execute("""
            CREATE TEMP TABLE companies(company_id TEXT PRIMARY KEY, metadata JSONB);
            CREATE TEMP TABLE company_voice_providers(
                company_id TEXT, kind TEXT, provider TEXT, model TEXT, voice TEXT, language TEXT,
                sample_rate INT, response_format TEXT, secrets JSONB
            );
            INSERT INTO companies VALUES ('a', '{"theme":"dark"}'), ('b', '{}');
            INSERT INTO company_voice_providers VALUES
            ('a','stt','cloud_ru','openai/whisper-large-v3',NULL,'ru',NULL,NULL,'{"api_key":"test-key"}'),
            ('a','tts','inference','speak','serena','ru',24000,'wav',NULL),
            ('b','stt','inference','listen',NULL,'en',NULL,NULL,NULL);
        """)
        await db.execute("""
            INSERT INTO companies VALUES ('c', '{"ai_providers":{"voice_tts":{"base_url":"https://example.test"}}}')
        """)
        for apply in (False, True):
            with pytest.raises(RuntimeError, match="company=c, role=voice_tts"):
                await migration.transfer(db, apply=apply)
        await db.execute("DELETE FROM companies WHERE company_id='c'")
        assert await migration.transfer(db, apply=False) == 3
        assert await db.fetchval("SELECT count(*) FROM company_voice_providers") == 3
        conflict = CompanyAIProviders(voice_stt=CompanyVoiceOverride(provider="inference", model="other"))
        await db.execute("UPDATE companies SET metadata=$1::jsonb WHERE company_id='b'",
                         json.dumps({METADATA_KEY: conflict.to_metadata_dict()}))
        with pytest.raises(RuntimeError, match="company=b"):
            await migration.transfer(db, apply=True)
        assert await db.fetchval("SELECT count(*) FROM company_voice_providers") == 3
        assert json.loads(await db.fetchval("SELECT metadata::text FROM companies WHERE company_id='a'")) == {"theme": "dark"}
        await db.execute("UPDATE companies SET metadata='{}' WHERE company_id='b'")
        assert await migration.transfer(db, apply=True) == 3
        assert await migration.transfer(db, apply=True) == 0
        raw = await db.fetchval("SELECT metadata::text FROM companies WHERE company_id='a'")
        assert "test-key" not in raw
        metadata = json.loads(raw)
        assert metadata["theme"] == "dark"
        saved = CompanyAIProviders.from_metadata(metadata)
        assert saved.voice_stt and saved.voice_stt.api_key_encrypted
        assert decrypt_secret(saved.voice_stt.api_key_encrypted) == "test-key"
        assert saved.voice_tts and saved.voice_tts.voice == "serena" and saved.voice_tts.response_format == "wav"
    finally:
        await db.close()
