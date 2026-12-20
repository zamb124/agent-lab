"""Перенос заполненной таблицы по независимым эталонным моментам каждого ключа."""

from pathlib import Path

from asyncpg import Connection
from pydantic import Field

from core.db.migrations import registered_migration_tables
from core.db.postgres_service_databases import open_postgres_connection
from core.db.service_registry import get_service_by_name
from core.models.base import StrictBaseModel
from core.utils.time import Instant, TimeZoneName


class TimeEvidence(StrictBaseModel):
    """Зона, в которой записаны старые цифры, и момент из первичного источника."""

    zone: TimeZoneName
    instant: Instant
    source: str = Field(pattern=r"\S")


class RowEvidence(StrictBaseModel):
    key: dict[str, str] = Field(min_length=1)
    values: dict[str, TimeEvidence | None] = Field(min_length=1)


class TableEvidence(StrictBaseModel):
    database: str
    table: str = Field(pattern=r"^[a-z_][a-z_0-9]*$")
    rows: list[RowEvidence] = Field(min_length=1)


async def reconcile_table(conn: Connection, evidence: TableEvidence, *, apply: bool) -> None:
    """Одна транзакция. Сопоставление по полному PK до и после изменения типа."""
    if await conn.fetchval("SELECT current_database()") != evidence.database:
        raise ValueError("Evidence belongs to a different database")
    table = f'public."{evidence.table}"'
    _ = await conn.execute("BEGIN")
    try:
        _ = await conn.execute("SET LOCAL lock_timeout = '2s'")
        _ = await conn.execute(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE")
        fields = await conn.fetch("""
            SELECT a.attname, a.atttypid::regtype::text AS kind,
                   EXISTS (SELECT FROM pg_index i WHERE i.indrelid=a.attrelid
                           AND i.indisprimary AND a.attnum = ANY(i.indkey)) AS pk
            FROM pg_attribute a WHERE a.attrelid=$1::regclass AND a.attnum > 0 AND NOT a.attisdropped
        """, table)
        keys = sorted(str(f["attname"]) for f in fields if f["pk"])
        columns = sorted(evidence.rows[0].values)
        types = {str(f["attname"]): str(f["kind"]) for f in fields}
        if not keys or any(not name.isidentifier() for name in keys + columns):
            raise ValueError("Invalid primary key or time columns")
        if any(types.get(name) not in {"timestamp without time zone", "timestamp with time zone"} for name in columns):
            raise ValueError("Unknown timestamp column")
        pending = {name for name, kind in types.items() if kind == "timestamp without time zone"}
        if not pending.issubset(columns):
            raise ValueError("Evidence must cover all unzoned columns")
        _ = await conn.execute("CREATE TEMP TABLE instant_proof (pk jsonb PRIMARY KEY, moments jsonb NOT NULL) ON COMMIT DROP")
        for row in evidence.rows:
            if sorted(row.key) != keys or sorted(row.values) != columns:
                raise ValueError("Incomplete primary key or timestamp evidence")
        _ = await conn.execute("""
            INSERT INTO instant_proof
            SELECT r->'key', r->'values' FROM jsonb_array_elements(($1::jsonb)->'rows') r
        """, evidence.model_dump_json())
        key_expr = "jsonb_build_object(" + ", ".join(f"'{k}', \"{k}\"::text" for k in keys) + ")"

        async def verify(unzoned: set[str]) -> None:
            checks: list[str] = []
            for name in columns:
                expected = f"(p.moments->'{name}'->>'instant')::timestamptz"
                if name in unzoned:
                    expected = f"({expected} AT TIME ZONE (p.moments->'{name}'->>'zone'))"
                checks.append(f't."{name}" IS DISTINCT FROM {expected}')
            mismatch = await conn.fetchval(f"""
                SELECT EXISTS (SELECT FROM (SELECT *, {key_expr} AS proof_key FROM {table}) t
                    FULL JOIN instant_proof p ON t.proof_key=p.pk
                    WHERE t.proof_key IS NULL OR p.pk IS NULL OR {" OR ".join(checks)})
            """)
            if mismatch:
                raise ValueError("Time evidence differs from stored rows")

        await verify(pending)
        if pending:
            _ = await conn.execute("""
                CREATE FUNCTION pg_temp.verified_instant(k jsonb, col text) RETURNS timestamptz
                LANGUAGE sql STABLE AS $$
                    SELECT (moments->col->>'instant')::timestamptz FROM pg_temp.instant_proof WHERE pk=k
                $$
            """)
            parts = [
                f"""ALTER COLUMN "{name}" TYPE timestamptz USING pg_temp.verified_instant({key_expr}, '{name}')"""
                for name in sorted(pending)
            ]
            _ = await conn.execute(f"ALTER TABLE {table} " + ", ".join(parts))
            _ = await conn.execute("DROP FUNCTION pg_temp.verified_instant(jsonb, text)")
            await verify(set())
        _ = await conn.execute("COMMIT" if apply else "ROLLBACK")
    except BaseException:
        _ = await conn.execute("ROLLBACK")
        raise


async def reconcile_evidence(service: str, path: Path, *, apply: bool) -> None:
    evidence = TableEvidence.model_validate_json(path.read_bytes())
    if evidence.table not in registered_migration_tables()[service]:
        raise ValueError("Evidence does not belong to this service")
    conn = await open_postgres_connection(get_service_by_name(service).get_db_url(), command_timeout=120)
    try:
        await reconcile_table(conn, evidence, apply=apply)
    finally:
        await conn.close()
