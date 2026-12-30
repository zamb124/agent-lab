"""Exercise the real backup and restore pipelines without a cluster or network credentials."""

from __future__ import annotations

import gzip
import hashlib
import subprocess
from pathlib import Path

import pytest

_BOOTSTRAP = b"DROP ROLE IF EXISTS platform_user;\nCREATE ROLE platform_user;\n"
_COMPLETE = (
    b"-- PostgreSQL database cluster dump\n" + _BOOTSTRAP +
    b"ALTER ROLE platform_user WITH LOGIN;\n-- Databases\nCOPY t FROM stdin;\n" + _BOOTSTRAP +
    b"\\.\n-- PostgreSQL database cluster dump complete\n--\n"
)
_SCRIPTS = Path(__file__).resolve().parents[2] / "deploy" / "scripts"


def _run(directory: Path, action: str, *args: str, reference: str = "") -> subprocess.CompletedProcess[str]:
    # Only this disposable command can receive kubectl's stdin. No host configuration is passed through.
    command = directory / "kubectl"
    _ = command.write_text("""#!/bin/sh
set -eu
case "$*" in
    *pg_dumpall*) cat source.sql ;;
    *ON_ERROR_STOP*) cat > restored.sql ;;
    *) exit 0 ;;
esac
""")
    command.chmod(0o700)
    return subprocess.run(
        ["bash", str(_SCRIPTS / f"{action}-postgres.sh"), *args], cwd=directory,
        env={"PATH": f"{directory}:/usr/bin:/bin", "YES": "1", "BACKUP_SHA256": reference},
        capture_output=True, text=True, check=False, timeout=15,
    )


def test_backup_has_restricted_permissions_and_never_replaces_a_copy(tmp_path: Path) -> None:
    source = tmp_path / "source.sql"
    _ = source.write_bytes(_COMPLETE)
    archive = tmp_path / "copy.sql.gz"
    result = _run(tmp_path, "backup", "--out", str(archive))
    assert result.returncode == 0, result.stderr
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert digest in result.stdout and archive.stat().st_mode & 0o077 == 0
    assert gzip.decompress(archive.read_bytes()) == _COMPLETE
    _ = source.write_bytes(b"partial SQL")
    assert _run(tmp_path, "backup", "--out", str(archive)).returncode != 0
    assert _run(tmp_path, "backup", "--out", "missing.sql.gz").returncode != 0
    assert not list(tmp_path.glob("missing.sql.gz*"))
    result = _run(tmp_path, "restore", str(archive), reference=digest)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "restored.sql").read_bytes() == _COMPLETE.replace(_BOOTSTRAP, b"", 1)


@pytest.mark.parametrize(("payload", "reference"), [
    (gzip.compress(_COMPLETE)[:-3], ""),
    (gzip.compress(b"partial SQL"), ""),
    (gzip.compress(_COMPLETE.split(b"-- Databases")[1]), ""),
    (gzip.compress(_COMPLETE), "0" * 64),
    (b"invalid gzip", ""),
], ids=["truncated", "partial", "missing-header", "wrong-digest", "not-gzip"])
def test_restore_never_streams_unverified_sql(tmp_path: Path, payload: bytes, reference: str) -> None:
    archive = tmp_path / "copy.sql.gz"
    _ = archive.write_bytes(payload)
    result = _run(tmp_path, "restore", str(archive), reference=reference)
    assert result.returncode != 0
    assert not (tmp_path / "restored.sql").exists()


def test_cluster_restore_keeps_owner_permissions_and_exact_rows() -> None:
    """Run the actual pg_dumpall/psql pair on isolated storage with the test stack image."""
    helpers = (_SCRIPTS / "_postgres-dump.sh").read_text()
    exercise = r"""
set -euo pipefail
export PGHOST=/tmp PGUSER=platform_user PGDATABASE=postgres
initdb -D /tmp/pg -U "$PGUSER" -A trust --no-locale -E UTF8 >/dev/null
pg_ctl -D /tmp/pg -o "-k /tmp -h ''" -l /tmp/pglog -w start
createdb platform_shared
createdb billing
psql -X -v ON_ERROR_STOP=1 -d platform_shared <<'SQL'
CREATE ROLE reader;
CREATE TABLE journal (id integer primary key, body text);
GRANT SELECT ON journal TO reader;
INSERT INTO journal VALUES (1,'CREATE ROLE platform_user;'), (2,'DROP ROLE IF EXISTS platform_user;'), (3,'Договор № 7');
SQL
psql -X -v ON_ERROR_STOP=1 -d billing -c 'CREATE TABLE invoices AS SELECT 123 AS amount'
pg_dumpall --clean --if-exists | gzip >/tmp/backup.gz
check_cluster_dump /tmp/backup.gz
psql -X -v ON_ERROR_STOP=1 -d platform_shared -c 'DELETE FROM journal'
dropdb billing
restore_cluster_stream /tmp/backup.gz | psql -X -q -v ON_ERROR_STOP=1
psql -XAt -v ON_ERROR_STOP=1 -d platform_shared <<'SQL'
SELECT tableowner, has_table_privilege('reader', 'journal', 'SELECT'), has_table_privilege('reader', 'journal', 'DELETE')
FROM pg_tables WHERE tablename='journal';
SELECT body FROM journal ORDER BY id;
SQL
psql -XAt -v ON_ERROR_STOP=1 -d billing -c 'SELECT amount FROM invoices'
"""
    result = subprocess.run(
        ["docker", "run", "-i", "--rm", "--pull=never", "--network", "none", "--user", "postgres",
         "--entrypoint", "bash", "agentlab-postgres:local"],
        input=helpers + "\n" + exercise, capture_output=True, text=True, timeout=45, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-5:] == [
        "platform_user|t|f", "CREATE ROLE platform_user;", "DROP ROLE IF EXISTS platform_user;", "Договор № 7", "123",
    ]
