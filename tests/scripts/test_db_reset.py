"""Публикации Sandbox при сбросе тестовых баз и остановке стенда."""

from pathlib import Path

import pytest

from core.config import get_settings
from core.db.postgres_service_databases import open_postgres_connection
from scripts.testing.db_reset import delete_tables_fallback, discard_lost_publications
from scripts.testing.sandbox_kata import prune_programs, published_image


@pytest.mark.asyncio
async def test_reset_keeps_only_publications_with_an_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unique_id: str,
) -> None:
    """Запись без образа привела бы к сборке, результат которой обязан совпасть со старым дайджестом."""
    monkeypatch.setenv("LINNEX_KATA_KIT", str(tmp_path))
    owner, stranger = f"owner_{unique_id}", f"stranger_{unique_id}"
    stored, removed = f"sha256:{'a' * 64}", f"sha256:{'b' * 64}"
    image = published_image(owner, stored)
    image.parent.mkdir(parents=True)
    image.touch()
    programs = {
        "1" * 64: (owner, stored),
        "2" * 64: (owner, removed),
        "3" * 64: (stranger, stored),
    }
    shared_url = get_settings().database.shared_url
    assert shared_url is not None
    connection = await open_postgres_connection(shared_url, command_timeout=30)
    try:
        # Временная таблица перекрывает общую только в этом соединении.
        _ = await connection.execute(
            "CREATE TEMP TABLE sandbox_programs (LIKE public.sandbox_programs INCLUDING ALL)"
        )
        for program_id, (company_id, digest) in programs.items():
            _ = await connection.execute(
                """INSERT INTO sandbox_programs
                (company_id, program_id, build_key, source_digest, manifest_digest, runtime_digest,
                 shim_digest, architecture, image_bytes, is_function, created_at)
                VALUES ($1, $2, $3, $4, $4, $4, $4, 'arm64', 1, TRUE, NOW())""",
                company_id, program_id, f"sha256:{program_id}", digest,
            )
        assert await discard_lost_publications(connection) == 1
        kept = await connection.fetch("SELECT program_id FROM sandbox_programs")
        assert [row["program_id"] for row in kept] == ["1" * 64]
    finally:
        await connection.close()


@pytest.mark.parametrize(("company", "digest"), [("", f"sha256:{'a' * 64}"), ("system", "a" * 64), ("system", "sha256:../x")])
def test_published_image_rejects_unscoped_paths(company: str, digest: str) -> None:
    with pytest.raises(ValueError, match="company and an OCI digest"):
        _ = published_image(company, digest)


@pytest.mark.parametrize(("limit", "system_kept"), [(6, True), (5, False)])
def test_prune_keeps_only_the_bounded_system_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unique_id: str, limit: int, system_kept: bool,
) -> None:
    """Одноразовые компании удаляются всегда, хранилище system живёт до своего предела."""
    monkeypatch.setenv("LINNEX_KATA_KIT", str(tmp_path))
    assert prune_programs(limit=limit) == 0
    digest = f"sha256:{'a' * 64}"
    images = {company: published_image(company, digest) for company in ("system", f"one_off_{unique_id}")}
    for image in images.values():
        blob = image.parents[1] / "blobs/sha256" / image.name
        blob.parent.mkdir(parents=True)
        image.parent.mkdir()
        _ = blob.write_bytes(b"layers")
        image.hardlink_to(blob)
    assert prune_programs(limit=limit) == (6 if system_kept else 12)
    assert images["system"].is_file() is system_kept
    assert not images[f"one_off_{unique_id}"].parents[1].exists()


def test_prune_never_touches_foreign_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LINNEX_KATA_KIT", str(tmp_path))
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "test-programs"
    (root / "documents").mkdir(parents=True)
    (root / ".DS_Store").touch()
    (root / ("c" * 64)).symlink_to(outside)
    assert prune_programs() == 0
    assert sorted(path.name for path in root.iterdir()) == [".DS_Store", "c" * 64, "documents"]
    assert outside.is_dir()


@pytest.mark.asyncio
async def test_delete_reset_restarts_only_owned_sequences() -> None:
    shared_url = get_settings().database.shared_url
    assert shared_url is not None
    connection = await open_postgres_connection(shared_url, command_timeout=30)
    try:
        _ = await connection.execute("""
            CREATE TEMP TABLE clear_me (id bigint GENERATED ALWAYS AS IDENTITY (START WITH 7));
            CREATE TEMP TABLE keep_me (id serial PRIMARY KEY);
            INSERT INTO clear_me DEFAULT VALUES;
            INSERT INTO keep_me DEFAULT VALUES;
        """)
        await delete_tables_fallback(connection, db_name="test", tables=["clear_me"])
        assert await connection.fetchval("INSERT INTO clear_me DEFAULT VALUES RETURNING id") == 7
        assert await connection.fetchval("INSERT INTO keep_me DEFAULT VALUES RETURNING id") == 2
    finally:
        await connection.close()
