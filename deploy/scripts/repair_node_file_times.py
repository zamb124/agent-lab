"""Repair unzoned file times only when the owning Files row proves the UTC instant."""

import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime

import asyncpg
from pydantic import TypeAdapter

from apps.flows.src.tasks.task_names import TASK_INIT_COMPANY_RESOURCES
from core.config import get_settings
from core.db.postgres_service_databases import open_postgres_connection
from core.files.file_ref import FileRef
from core.tasks import enqueue
from core.types import JsonObject

_REFS = TypeAdapter(list[FileRef])
_RAW_REFS = TypeAdapter(list[JsonObject])
_POSITIONS = TypeAdapter(list[int])


async def repair(flows: asyncpg.Connection, shared: asyncpg.Connection, *, apply: bool) -> set[str]:
    companies: set[str] = set()
    async with flows.transaction():
        rows = await flows.fetch(r"""
            SELECT company_id, node_id, files, jsonb_agg(ordinality - 1) AS positions
            FROM nodes CROSS JOIN LATERAL jsonb_array_elements(files) WITH ORDINALITY AS item(f, ordinality)
            WHERE source = 'file'
              AND f->>'created_at' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?$'
            GROUP BY company_id, node_id, files
            ORDER BY company_id, node_id
        """)
        for row in rows:
            company, node, original = str(row["company_id"]), str(row["node_id"]), str(row["files"])
            refs = _RAW_REFS.validate_json(original)
            for idx in _POSITIONS.validate_json(str(row["positions"])):
                ref = refs[idx]
                stamp = str(ref["created_at"]) + "Z"
                canonical = await shared.fetchval(
                    "SELECT created_at FROM files WHERE company_id=$1 AND file_id=$2", company, ref["file_id"],
                )
                if canonical != datetime.fromisoformat(stamp):
                    raise ValueError("File owner or time mismatch. No changes applied.")
                ref["created_at"] = stamp
            _ = _REFS.validate_python(refs)
            updated = _RAW_REFS.dump_json(refs).decode()
            if apply:
                result = await flows.execute(
                    "UPDATE nodes SET files=$1::jsonb WHERE company_id=$2 AND node_id=$3 AND files=$4::jsonb AND source='file'",
                    updated, company, node, original,
                )
                if result != "UPDATE 1":
                    raise RuntimeError("Node changed during repair")
            companies.add(company)
    print("updated" if apply else "candidates", len(rows))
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
