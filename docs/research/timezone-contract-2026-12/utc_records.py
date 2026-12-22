"""Проверка времени публичных DTO на одноразовом PostgreSQL с миграциями shared."""

import asyncio
import hashlib
import secrets
from contextlib import ExitStack

from oxyde import db
from oxyde.migrations import apply_migrations
from pydantic import ValidationError

from apps.frontend.models import ApiKeyCreated, ApiKeyListItem
from apps.frontend.realtime.company_operations import ApiKeyRenamed
from apps.office.events import OfficeDocumentSavedPayload
from core.context import reset_context, set_context
from core.models.api_key import ApiKeyRecord
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.utils.time import format_instant, utcnow

from .recovery import port, postgres
from .rehearse import connect


async def verify(url: str) -> None:
    conn = await connect(url)
    await db.init(default=url, shared=url)
    token = set_context(
        Context(
            user=User(
                user_id="owner", name="Owner", companies={"qa": ["owner"]}, active_company_id="qa"
            ),
            active_company=Company(company_id="qa", name="QA", members={"owner": ["owner"]}),
        )
    )
    try:
        await apply_migrations("migrations/shared")
        await conn.execute("SET TIME ZONE 'Asia/Kathmandu'")
        start = utcnow()
        row, secret = await ApiKeyRecord.issue(
            company_id="qa", name="UTC", scopes=["agents:read"], created_by="owner"
        )
        assert start <= row.created_at <= utcnow()
        assert row.key_hash == hashlib.sha256(secret.encode()).hexdigest()
        assert row.key_prefix == secret[:12]
        stamp = format_instant(row.created_at)
        issued = ApiKeyCreated.from_record(row, secret).model_dump(mode="json")
        assert issued["secret"] == secret
        assert issued["created_at"] == stamp and issued["last_used"] is None
        assert "key_hash" not in issued
        await ApiKeyRecord.touch_last_used(row.key_id, "qa")
        renamed = await ApiKeyRecord.update_name_by_key_id(row.key_id, "qa", "New")
        assert renamed is not None
        updated = ApiKeyRenamed.model_validate(renamed, from_attributes=True).model_dump(
            mode="json"
        )
        (listed,), total = await ApiKeyRecord.page_active_by_created_at_desc("qa")
        assert total == 1
        item = ApiKeyListItem.model_validate(listed, from_attributes=True).model_dump(mode="json")
        actual = await conn.fetchrow(
            "SELECT created_at,last_used FROM api_keys WHERE key_id=$1", row.key_id
        )
        assert actual and item["created_at"] == stamp == format_instant(actual["created_at"])
        assert item["last_used"] == format_instant(actual["last_used"])
        assert updated == {**item, "success": True} and item["name"] == "New"
        assert "secret" not in item and "key_hash" not in item
        assert await ApiKeyRecord.revoke(row.key_id, "qa")
        assert await ApiKeyRecord.update_name_by_key_id(row.key_id, "qa", "Late") is None
        assert await ApiKeyRecord.page_active_by_created_at_desc("qa") == ([], 0)
        print("OK PostgreSQL, create/list/rename DTO, last_used, revoked key")
        stamp = "2026-10-25T01:30:00.123450Z"
        saved = {"file_id": "doc", "company_id": "qa", "updated_at": stamp}
        assert (
            OfficeDocumentSavedPayload.model_validate(saved).model_dump(mode="json")["updated_at"]
            == stamp
        )
        for bad in (None, 0, stamp[:-1], stamp[:-1] + "+03:00", stamp[:-1] + "-00:00"):
            try:
                OfficeDocumentSavedPayload.model_validate({**saved, "updated_at": bad})
            except ValidationError:
                continue
            raise AssertionError(f"Accepted invalid timestamp {bad}")
        print("OK Office UTC payload, microseconds, 5 invalid inputs")
    finally:
        reset_context(token)
        await db.close()
        await conn.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Требуются включённые assert")
    with ExitStack() as stack:
        password = secrets.token_hex(24)
        cid = postgres(stack, password)
        asyncio.run(
            verify(f"postgresql://postgres:{password}@127.0.0.1:{port(cid, 5432)}/postgres")
        )
