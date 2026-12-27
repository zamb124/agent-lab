"""Restore proven UTC offsets for stored node and built-in assistant file references."""

import argparse
import asyncio
import re
from contextlib import AsyncExitStack
from datetime import datetime

import asyncpg
from pydantic import TypeAdapter

from apps.flows.src.services.platform_assistant_skills import PLATFORM_ASSISTANT_SEED_SKILL_IDS
from apps.flows.src.tasks.task_names import TASK_INIT_COMPANY_RESOURCES
from core.config import get_settings
from core.db.postgres_service_databases import open_postgres_connection
from core.files.file_ref import FileRef
from core.tasks import enqueue
from core.types import JsonObject

_REFS = TypeAdapter(list[FileRef])
_RAW_REFS = TypeAdapter(list[JsonObject])
_NAIVE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?")


async def repair(flows: asyncpg.Connection, shared: asyncpg.Connection, *, apply: bool) -> set[str]:
    companies: set[str] = set()
    count = 0
    async with flows.transaction():
        for table, field, key, predicate in (
            ("nodes", "files", "node_id", "source = 'file'"),
            ("agent_skills", "references", "agent_skill_id", "TRUE"),
            ("agent_skills", "assets", "agent_skill_id", "TRUE"),
        ):
            rows = await flows.fetch(f"""
                SELECT company_id, {key} AS parent, "{field}" AS refs
                FROM {table}
                WHERE {predicate} AND jsonb_array_length("{field}") > 0
                ORDER BY company_id, {key}
            """)
            for row in rows:
                company, parent, original = str(row["company_id"]), str(row["parent"]), str(row["refs"])
                refs = _RAW_REFS.validate_json(original)
                changed = False
                for ref in refs:
                    raw = ref.get("created_at")
                    if not isinstance(raw, str) or not _NAIVE.fullmatch(raw):
                        continue
                    stamp = raw + "Z"
                    owner = await shared.fetchrow(
                        "SELECT company_id, created_at FROM files WHERE file_id=$1", ref["file_id"],
                    )
                    if owner is not None:
                        if owner["company_id"] != company or owner["created_at"] != datetime.fromisoformat(stamp):
                            raise ValueError("File owner or time mismatch. No changes applied.")
                    # Built-in references were serialized from FileRecord.created_at (UTC)
                    # even before the offset became mandatory. The seed can replace expired files.
                    elif not (
                        table == "agent_skills" and field == "references" and ref.get("is_public") is True
                        and ref.get("file_id") and parent in PLATFORM_ASSISTANT_SEED_SKILL_IDS
                    ):
                        raise ValueError("Missing canonical file. No changes applied.")
                    ref["created_at"] = stamp
                    count += 1
                    changed = True
                if not changed:
                    continue
                _ = _REFS.validate_python(refs)
                updated = _RAW_REFS.dump_json(refs).decode()
                if apply:
                    result = await flows.execute(
                        f'UPDATE {table} SET "{field}"=$1::jsonb WHERE company_id=$2 AND {key}=$3 '
                        + f'AND "{field}"=$4::jsonb AND {predicate}',
                        updated, company, parent, original,
                    )
                    if result != "UPDATE 1":
                        raise RuntimeError("Attachment changed during repair")
                companies.add(company)
    print("updated" if apply else "candidates", count)
    return companies


async def main(*, apply: bool, resume: bool) -> None:
    db = get_settings().database
    if not db.flows_url or not db.shared_url:
        raise RuntimeError("Requires Flows and shared databases")
    async with AsyncExitStack() as stack:
        flows = await open_postgres_connection(db.flows_url, command_timeout=30)
        _ = stack.push_async_callback(flows.close)
        shared = await open_postgres_connection(db.shared_url, command_timeout=30)
        _ = stack.push_async_callback(shared.close)
        changed = await repair(flows, shared, apply=apply)
        if apply and resume:
            for company in sorted(changed.intersection({"demo", "system"})):
                row = await shared.fetchrow("SELECT name, subdomain FROM companies WHERE company_id=$1", company)
                if row is None:
                    raise RuntimeError("Missing bootstrap company")
                _ = await enqueue(
                    TASK_INIT_COMPANY_RESOURCES, company_id=company,
                    company_name=str(row["name"]), subdomain=str(row["subdomain"] or ""),
                    background_kind="company_init",
                )
                print("queued", company)


class _Arguments(argparse.Namespace):
    apply: bool = False
    resume: bool = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--apply", action="store_true")
    _ = parser.add_argument("--resume", action="store_true", help="Requeue changed bootstrap companies")
    args = parser.parse_args(namespace=_Arguments())
    asyncio.run(main(apply=args.apply, resume=args.resume))
