"""InferenceModel: desired-state каталог в Postgres (shared).

Реальная БД тестового стека (``make test-up``): seed, tombstone ``deleted``,
статусная машина download/delete, ``to_entry`` round-trip.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

import pytest
from oxyde import atomic

from core.config.models import (
    GIGAAM_CODE_REVISION,
    InferenceSTTModelEntry,
    InferenceTextModelEntry,
    InferenceTTSModelEntry,
)
from core.models.inference_model import (
    InferenceModel,
)

pytestmark = pytest.mark.timeout(30)


@asynccontextmanager
async def _private_placements() -> AsyncIterator[None]:
    """The live worker must never claim a unit test's rows or see its recovery sweep."""
    class Rollback(Exception):
        pass

    with suppress(Rollback):
        async with atomic(using="shared"):
            yield
            # recover_placements touches every ready generation, including
            # the stack's. Deleting just this test's rows cannot undo that.
            raise Rollback


async def _cleanup(api_model_id: str) -> None:
    row = await InferenceModel.by_api_model_id(api_model_id)
    if row is not None:
        await row.delete()


async def test_upsert_seed_creates_pending_and_is_idempotent(unique_id):
    api_id = f"emb-{unique_id}"
    async with _private_placements():
        pair = InferenceTextModelEntry(api_model_id=api_id, hf_model_id="x/y-emb")
        row = await InferenceModel.upsert_seed(kind="embedding", entry=pair)
        assert row is not None
        assert row.status == "pending"
        assert row.kind == "embedding"
        assert row.hf_model_id == "x/y-emb"

        again = await InferenceModel.upsert_seed(kind="embedding", entry=pair)
        assert again is not None
        assert again.model_id == row.model_id


async def test_upsert_seed_does_not_resurrect_deleted_tombstone(unique_id):
    api_id = f"tomb-{unique_id}"
    async with _private_placements():
        pair = InferenceTextModelEntry(api_model_id=api_id, hf_model_id="x/y")
        row = await InferenceModel.upsert_seed(kind="embedding", entry=pair)
        assert row is not None
        row = await row.request_status("deleting")
        assert await row.transition("deleting", "deleted")
        row = await InferenceModel.require(row.model_id)
        assert row.status == "deleted"

        skipped = await InferenceModel.upsert_seed(kind="embedding", entry=pair)
        assert skipped is None
        still = await InferenceModel.by_api_model_id(api_id)
        assert still is not None and still.status == "deleted"
        ready_ids = {r.api_model_id for r in await InferenceModel.list_ready_by_created_at_asc()}
        assert api_id not in ready_ids


async def test_create_or_replace_pending_and_download_claim(unique_id):
    api_id = f"dl-{unique_id}"
    async with _private_placements():
        pair = InferenceTextModelEntry(api_model_id=api_id, hf_model_id="x/y-dl")
        row = await InferenceModel.create_or_replace(
            kind="rerank", entry=pair
        )
        assert row.status == "pending"
        ready_ids = {r.api_model_id for r in await InferenceModel.list_ready_by_created_at_asc()}
        assert api_id not in ready_ids

        claimed = await InferenceModel.claim_next_pending_download_by_created_at_asc()
        assert claimed is not None and claimed.model_id == row.model_id
        assert claimed.status == "downloading"

        claimed.artifact_revision = "pinned"
        assert claimed.generation
        assert await claimed.transition("downloading", "warming")
        assert not await claimed.transition("downloading", "ready")
        assert await claimed.transition("warming", "ready")
        ready_ids = {r.api_model_id for r in await InferenceModel.list_ready_by_created_at_asc()}
        assert api_id in ready_ids


async def test_recover_placements_recovers_queue(unique_id):
    api_id = f"crash-{unique_id}"
    async with _private_placements():
        pair = InferenceTextModelEntry(api_model_id=api_id, hf_model_id="x/y-c")
        row = await InferenceModel.create_or_replace(
            kind="embedding", entry=pair
        )
        assert await InferenceModel.objects.filter(model_id=row.model_id).update(status="downloading") == 1
        moved = await InferenceModel.recover_placements()
        assert moved >= 1
        after = await InferenceModel.require(row.model_id)
        assert after.status == "pending"
    assert await InferenceModel.by_api_model_id(api_id) is None


async def test_deleting_claim_and_tombstone(unique_id):
    api_id = f"del-{unique_id}"
    async with _private_placements():
        pair = InferenceTextModelEntry(api_model_id=api_id, hf_model_id="x/y-del")
        row = await InferenceModel.create_or_replace(
            kind="embedding", entry=pair
        )
        row = await row.request_status("deleting")
        assert await InferenceModel.next_deletion_by_created_at_asc({api_id}) is None
        claimed = await InferenceModel.next_deletion_by_created_at_asc(set())
        assert claimed is not None and claimed.model_id == row.model_id
        assert await claimed.transition("deleting", "deleted")
        tombstone = await InferenceModel.require(row.model_id)
        assert tombstone.status == "deleted"


async def test_to_entry_round_trip_typed_speech_params(unique_id):
    api_id = f"stt-{unique_id}"
    async with _private_placements():
        stt = InferenceSTTModelEntry(
            api_model_id=api_id,
            hf_model_id="ai-sage/GigaAM-v3",
            revision=GIGAAM_CODE_REVISION,
            backend="gigaam",
        )
        row = await InferenceModel.upsert_seed(kind="stt", entry=stt)
        assert row is not None
        entry = row.to_entry()
        assert isinstance(entry, InferenceSTTModelEntry)
        assert entry.revision == GIGAAM_CODE_REVISION
        assert entry.backend == "gigaam"


async def test_to_entry_tts_keeps_synthesis_locale(unique_id):
    api_id = f"tts-{unique_id}"
    async with _private_placements():
        tts = InferenceTTSModelEntry(
            api_model_id=api_id,
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="serena",
            sample_rate=24000,
            synthesis_locale="ru",
        )
        row = await InferenceModel.upsert_seed(kind="tts", entry=tts)
        assert row is not None
        entry = row.to_entry()
        assert isinstance(entry, InferenceTTSModelEntry)
        assert entry.synthesis_locale == "ru"
        assert entry.voice == "serena"


async def test_replace_only_warmed_generation_and_restore_exact_revision(unique_id):
    api_id = f"swap-{unique_id}"
    async with _private_placements():
        active = await InferenceModel.objects.create(instance=InferenceModel(
            model_id=api_id, kind="rerank", api_model_id=api_id, hf_model_id="a/old",
            status="ready", generation="g1", ready_until=InferenceModel.deadline(), artifact_revision="pinned", artifact_digest="hash",
        ))
        entry = InferenceTextModelEntry(api_model_id=api_id, hf_model_id="b/new", revision="main")
        pending = await active.stage("g1", entry)
        with pytest.raises(ValueError):
            await active.stage("g1", entry)
        assert pending.status == "ready" and pending.to_entry().hf_model_id == "a/old"
        assert pending.for_warmup(pending.candidate_id) is None
        assert await pending.advance_replacement("pending", "downloading")
        assert await pending.advance_replacement("downloading", "failed", error="download failed")
        failed = await InferenceModel.require(active.model_id)
        assert failed.generation == "g1" and failed.status == "ready"
        staged = await failed.stage("g1", entry)
        assert staged.candidate_id != pending.candidate_id
        assert not await pending.advance_replacement("pending", "downloading")
        target = staged.candidate_view()
        target.artifact_revision = "newsha"
        target.artifact_digest = "newhash"
        assert await staged.advance_replacement("pending", "downloading")
        assert await staged.advance_replacement("downloading", "warming", target=target)
        warmed = await InferenceModel.require(active.model_id)
        assert warmed.for_warmup("g1") is None
        candidate = warmed.for_warmup(target.generation)
        assert candidate is not None and candidate.artifact_revision == "newsha"
        assert await warmed.advance_replacement("warming", "ready", target=target)
        live = await InferenceModel.require(active.model_id)
        assert live.hf_model_id == "b/new" and live.generation == target.generation
        with pytest.raises(ValueError):
            await live.stage("g1", entry)
        assert live.generation
        restored = await live.stage(live.generation, None)
        assert restored.candidate_view().profile() == active.profile()


async def test_embedding_requires_distinct_index_identity():
    active = InferenceModel(kind="embedding", api_model_id="a", hf_model_id="a/old", generation="g")
    with pytest.raises(ValueError, match="reindex"):
        await active.stage("g", InferenceTextModelEntry(api_model_id="a", hf_model_id="b/new"))


async def test_cancel_replacement_fences_late_publication_and_stale_commands(unique_id):
    async with _private_placements():
        active = await InferenceModel.objects.create(instance=InferenceModel(
            model_id=unique_id, kind="rerank", api_model_id=unique_id, hf_model_id="old/model",
            status="ready", generation="live", artifact_revision="v1", ready_until=InferenceModel.deadline(),
        ))
        entry = InferenceTextModelEntry(api_model_id=unique_id, hf_model_id="new/model")
        staged = await active.stage("live", entry)
        target = staged.candidate_view()
        target.artifact_revision = "v2"
        assert await staged.advance_replacement("pending", "downloading")
        assert await staged.advance_replacement("downloading", "warming", target=target)
        assert staged.candidate_id
        cancelled = await staged.cancel_replacement(staged.candidate_id)
        assert cancelled.routable and cancelled.generation == "live" and cancelled.candidate is None
        assert not await staged.advance_replacement("warming", "ready", target=target)
        next_attempt = await cancelled.stage("live", entry)
        with pytest.raises(ValueError):
            await cancelled.cancel_replacement(staged.candidate_id)
        with pytest.raises(ValueError):
            await cancelled.request_status("deleting")
        current = await InferenceModel.require(unique_id)
        assert current.candidate_id == next_attempt.candidate_id
        assert current.generation == "live"



async def test_public_identity_is_reserved_across_concurrent_commands(unique_id: str) -> None:
    api_id = f"Embedding-{unique_id}"
    entry = InferenceTextModelEntry(api_model_id=api_id, hf_model_id="repo/weights")
    folded = entry.model_copy(update={"api_model_id": api_id.lower()})
    try:
        rows = await asyncio.gather(*(
            InferenceModel.create_or_replace(kind="embedding", entry=entry) for _ in range(8)
        ))
        assert len({row.model_id for row in rows}) == 1
        assert all(row.api_model_id == api_id for row in rows)
        with pytest.raises(ValueError, match="already in use"):
            await InferenceModel.create_or_replace(kind="rerank", entry=folded)
        removed = await rows[0].request_status("deleting")
        assert await removed.transition("deleting", "deleted")
        with pytest.raises(ValueError, match="already in use"):
            await InferenceModel.upsert_seed(kind="embedding", entry=folded)
        assert await InferenceModel.by_api_model_id(folded.api_model_id) is None
        assert await InferenceModel.upsert_seed(kind="embedding", entry=entry) is None
    finally:
        await _cleanup(api_id)
        await _cleanup(folded.api_model_id)
