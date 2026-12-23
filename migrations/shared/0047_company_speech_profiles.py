"""Consolidate speech into the encrypted AI profile.

For a populated database stop writers at 0046, run this module to validate,
then run with --apply and execute the normal schema migration. Empty databases
require only the normal migration. Both steps reject unaccounted rows.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import TYPE_CHECKING

from oxyde.migrations import MigrationContext

if TYPE_CHECKING:
    from asyncpg import Connection

depends_on = "0046_company_voice_settings"

# Endpoint settings cannot be silently discarded, including on companies
# that have no separate speech rows. A custom connection must own them.
_INLINE_TRANSPORT = """
    SELECT company_id, role_name FROM companies
    CROSS JOIN (VALUES ('voice_stt'), ('voice_tts'), ('voice_vad')) AS roles(role_name)
    WHERE (metadata::jsonb -> 'ai_providers' -> role_name)
        ?| ARRAY['base_url', 'folder_id', 'extra_request_headers']
    ORDER BY company_id, role_name
    LIMIT 1
"""


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
        ctx.execute("LOCK TABLE company_voice_providers IN ACCESS EXCLUSIVE MODE")
        ctx.execute(f"""
            DO $$ BEGIN
                IF EXISTS ({_INLINE_TRANSPORT}) THEN
                    RAISE EXCEPTION 'Pending speech connection settings. Run migrations.shared.0047_company_speech_profiles';
                END IF;
                IF EXISTS (SELECT FROM company_voice_providers) THEN
                    RAISE EXCEPTION 'Pending speech profiles. Run migrations.shared.0047_company_speech_profiles before upgrade';
                END IF;
            END $$
        """)
    ctx.drop_table("company_voice_providers")


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Restore the pre-transfer snapshot to recover separate speech profiles")


async def transfer(connection: Connection, *, apply: bool) -> int:
    from core.types import parse_json_object
    from core.ai.company_settings import (
        METADATA_KEY,
        CompanyAIProviders,
        CompanyVoiceOverride,
        decrypt_secret,
        encrypt_secret,
    )

    async with connection.transaction():
        _ = await connection.execute("SET LOCAL lock_timeout = '2s'")
        _ = await connection.execute("LOCK TABLE company_voice_providers IN SHARE ROW EXCLUSIVE MODE")
        conflict = await connection.fetchrow(_INLINE_TRANSPORT)
        if conflict:
            raise RuntimeError(
                f"Move speech transport to a connection for company={conflict['company_id']}, role={conflict['role_name']}"
            )
        rows = await connection.fetch("""
            SELECT company_id, kind, provider, model, voice, language, sample_rate, response_format,
                   secrets::text AS credentials
              FROM company_voice_providers ORDER BY company_id, kind
        """)
        for row in rows:
            company_id, kind = row["company_id"], row["kind"]
            try:
                if kind not in ("stt", "tts", "vad"):
                    raise ValueError
                raw = await connection.fetchval(
                    "SELECT metadata::text FROM companies WHERE company_id = $1 FOR UPDATE", company_id,
                )
                credentials = row["credentials"]
                if not isinstance(raw, str) or (credentials is not None and not isinstance(credentials, str)):
                    raise ValueError
                metadata = parse_json_object(raw)
                providers = CompanyAIProviders.from_metadata(metadata)
                keys = parse_json_object(credentials) if credentials and credentials != "null" else {}
                if keys and (row["provider"] != "cloud_ru" or set(keys) != {"api_key"}):
                    raise ValueError
                key = keys.get("api_key")
                if key is not None and not isinstance(key, str):
                    raise ValueError
                profile = CompanyVoiceOverride.model_validate({
                    "provider": row["provider"], "model": row["model"], "voice": row["voice"],
                    "language": row["language"], "sample_rate": row["sample_rate"],
                    "response_format": row["response_format"], "api_key_encrypted": encrypt_secret(key) if key else None,
                })
                previous = providers.speech_profile(kind)
                if previous:
                    if previous.api_key_encrypted:
                        if decrypt_secret(previous.api_key_encrypted) != key:
                            raise ValueError
                        profile.api_key_encrypted = previous.api_key_encrypted
                    if previous != profile:
                        raise ValueError
                metadata[METADATA_KEY] = providers.with_speech_profile(kind, profile).to_metadata_dict()
            except (ValueError, TypeError, AttributeError):
                raise RuntimeError(f"Resolve speech profile conflict for company={company_id}, kind={kind}") from None
            if apply:
                result = await connection.execute(
                    "UPDATE companies SET metadata = $2::jsonb WHERE company_id = $1", company_id, json.dumps(metadata),
                )
                if result != "UPDATE 1":
                    raise RuntimeError("Speech profile write was not confirmed")
        if apply and rows:
            result = await connection.execute("DELETE FROM company_voice_providers")
            if result != f"DELETE {len(rows)}":
                raise RuntimeError("Speech profile count changed")
        return len(rows)


async def main() -> None:
    from core.config import get_settings
    from core.db.postgres_service_databases import open_postgres_connection
    from core.di.platform_brand import brand_context

    if sys.argv[1:] not in ([], ["--apply"]):
        raise SystemExit(__doc__)
    apply = sys.argv[1:] == ["--apply"]
    settings = get_settings()
    url = settings.database.shared_url
    if not url:
        raise ValueError("database.shared_url is required")
    with brand_context(settings):
        connection = await open_postgres_connection(url, command_timeout=60)
        try:
            count = await transfer(connection, apply=apply)
        finally:
            await connection.close()
    print("Transferred" if apply else "Validated", count, "speech profiles")


if __name__ == "__main__":
    asyncio.run(main())
