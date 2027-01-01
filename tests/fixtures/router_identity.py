"""Exercise the same read and generation lock as the two sides of an admission."""

from hashlib import sha256
from time import monotonic

from oxyde import execute_raw

from core.models.api_key import ApiKeyRecord, RouterKeyAccess
from core.types import require_json_object


async def active_router_key(secret: str, *, mark_used: bool = False) -> RouterKeyAccess | None:
    start = monotonic()
    rows = await execute_raw(
        "SELECT snapshot, previous FROM router_identity($1)",
        [sha256(secret.encode()).hexdigest()], using="shared",
    )
    if not rows:
        return None
    row = require_json_object(rows[0], "Router key")
    snapshot, previous = row["snapshot"], row["previous"]
    assert isinstance(snapshot, str) and isinstance(previous, bool)
    grant = RouterKeyAccess.from_snapshot(snapshot, start)
    if not grant.valid():
        return None
    if mark_used:
        return await ApiKeyRecord.router_generation(grant, previous=previous, mark_used=True)
    return grant
