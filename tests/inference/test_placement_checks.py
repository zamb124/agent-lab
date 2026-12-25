"""Resource checks, revision pinning and probe validation before publication."""

from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from huggingface_hub import constants
from huggingface_hub.file_download import DryRunFileInfo

from apps.inference import artifacts
from apps.inference.artifacts import _planned_revision, install_snapshot, release_snapshots
from core.config.models import GIGAAM_CODE_REVISION, InferenceInfraConfig, InferenceSTTModelEntry
from core.models.inference_model import InferenceModel
from core.types import JsonObject

pytestmark = pytest.mark.inference_cpu


def test_disk_budget_excludes_cache_and_rejects_inconsistent_revisions() -> None:
    def entry(commit: str, size: int | None, cached: bool = False) -> DryRunFileInfo:
        return DryRunFileInfo(
            commit_hash=commit, file_size=size, filename="weights", local_path="weights",
            is_cached=cached, will_download=not cached,
        )

    files = [entry("one", 9000, True), entry("one", 100)]
    assert _planned_revision(files, 1024**2 + 100, 1) == "one"
    with pytest.raises(MemoryError):
        _planned_revision(files, 1024**2 + 99, 1)
    with pytest.raises(ValueError):
        _planned_revision(files + [entry("two", 1)], 200, 0)
    with pytest.raises(ValueError):
        _planned_revision([entry("one", None)], 200, 0)


def test_memory_check_uses_tightest_limit(tmp_path: Path) -> None:
    from apps.inference.runtime import available_ram

    assert available_ram(tmp_path, tmp_path) is None
    (tmp_path / "meminfo").write_text("MemAvailable: 1024 kB")
    (tmp_path / "memory.max").write_text("max")
    assert available_ram(tmp_path, tmp_path) == 1024**2
    (tmp_path / "memory.max").write_text("2048")
    (tmp_path / "memory.current").write_text("512")
    assert available_ram(tmp_path, tmp_path) == 1536


@pytest.mark.parametrize(("kind", "data"), [
    ("rerank", {"scores": []}), ("embedding", {"data": [], "model": "m"}),
    ("tts", {"text": "not audio"}), ("stt", {"text": None}), ("vad", {"segments": [{}]}),
])
def test_nonempty_response_is_not_proof_of_readiness(kind, data) -> None:
    from apps.inference.model_ops import _check_probe

    row = InferenceModel(api_model_id="m", hf_model_id="test/m", kind=kind)
    with pytest.raises(ValueError):
        _check_probe(row, httpx2.Response(200, json=data))


def test_probe_checks_published_dimension_even_for_a_normalized_vector() -> None:
    from apps.inference.model_ops import _check_probe

    row = InferenceModel(api_model_id="m", hf_model_id="test/m", kind="embedding", params={"dimension": 3})
    response = httpx2.Response(200, json={"model": "m", "data": [{"index": 0, "embedding": [1, 0]}]})
    with pytest.raises(ValueError, match="dimension mismatch"):
        _check_probe(row, response)
    row.params = {"dimension": 2}
    _check_probe(row, response)


def test_pinned_snapshot_restarts_locally_and_rejects_changed_weights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    revision = "a" * 40
    path = tmp_path / "models--fixture--rank" / "snapshots" / revision
    path.mkdir(parents=True)
    weights = path / "weights"
    _ = weights.write_bytes(b"pinned")
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(artifacts, "HF_HUB_OFFLINE", True)
    row = InferenceModel(
        api_model_id="rank", hf_model_id="fixture/rank", kind="rerank", artifact_revision=revision,
    )
    cfg = InferenceInfraConfig()
    installed = install_snapshot(row, cfg)
    assert installed[0] == revision
    row.artifact_digest = installed[1]
    monkeypatch.setattr(artifacts, "HF_HUB_OFFLINE", False)
    assert install_snapshot(row, cfg) == installed
    # Excluded companion files are not part of the pinned artifact digest.
    _ = (path / "README.md").write_bytes(b"model card")
    assert install_snapshot(row, cfg) == installed
    _ = weights.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Artifact changed"):
        _ = install_snapshot(row, cfg)


def test_silero_validates_artifact_bytes_on_restore() -> None:
    row = InferenceModel(api_model_id="m", hf_model_id="snakers4/silero-vad", kind="vad")
    cfg = InferenceInfraConfig()
    revision, digest = install_snapshot(row, cfg)
    assert revision and len(digest) == 64
    row.artifact_digest = "a" * 64
    with pytest.raises(ValueError, match="artifact changed"):
        install_snapshot(row, cfg)


def test_gigaam_profile_pins_approved_revision() -> None:
    assert InferenceSTTModelEntry(api_model_id="m", hf_model_id="ai-sage/GigaAM-v3").revision == GIGAAM_CODE_REVISION
    with pytest.raises(ValueError, match="Unsupported GigaAM"):
        InferenceSTTModelEntry(api_model_id="m", hf_model_id="ai-sage/GigaAM-v3", revision="main")


async def test_release_preserves_aliases_rollback_and_shared_blobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unique_id: str,
) -> None:
    monkeypatch.setattr(artifacts, "HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(artifacts, "HF_HUB_OFFLINE", False)
    repo = tmp_path / "models--fixture--rank"
    blobs = repo / "blobs"
    blobs.mkdir(parents=True)
    shared = blobs / "shared"
    _ = shared.write_bytes(b"tokenizer")
    snapshots = repo / "snapshots"
    displaced, previous, active, candidate, cancelled = (letter * 40 for letter in "abcde")
    for revision in (displaced, previous, active, candidate, cancelled):
        path = snapshots / revision
        path.mkdir(parents=True)
        weights = blobs / revision
        _ = weights.write_bytes(revision.encode())
        (path / "weights").symlink_to(weights)
        (path / "tokenizer").symlink_to(shared)

    def profile(revision: str) -> JsonObject:
        return {"hf_model_id": "fixture/rank", "artifact_revision": revision}

    primary = await InferenceModel.objects.create(instance=InferenceModel(
        model_id=uuid4().hex, api_model_id=f"rank-{unique_id}", kind="rerank",
        hf_model_id="fixture/rank", status="ready", generation=uuid4().hex,
        ready_until=InferenceModel.deadline(), artifact_revision=active, previous=profile(previous),
        candidate=profile(candidate), candidate_status="warming", candidate_id=uuid4().hex,
    ))
    alias = await InferenceModel.objects.create(instance=InferenceModel(
        model_id=uuid4().hex, api_model_id=f"alias-{unique_id}", kind="rerank",
        hf_model_id="fixture/rank", status="failed", artifact_revision=displaced,
    ))
    try:
        await release_snapshots(*(profile(r) for r in (displaced, previous, active, candidate, cancelled)))
        assert {p.name for p in snapshots.iterdir()} == {displaced, previous, active, candidate}
        assert not (blobs / cancelled).exists()
        assert shared.read_bytes() == b"tokenizer"

        deleting = await alias.request_status("deleting")
        await release_snapshots(deleting.profile(), removing=deleting.model_id)
        assert {p.name for p in snapshots.iterdir()} == {previous, active, candidate}
        assert not (blobs / displaced).exists()
        assert (snapshots / active / "tokenizer").read_bytes() == b"tokenizer"

        assert primary.candidate_id
        _ = await primary.cancel_replacement(primary.candidate_id)
        monkeypatch.setattr(artifacts, "HF_HUB_OFFLINE", True)
        await release_snapshots(primary.candidate)
        assert (snapshots / candidate).exists()
        monkeypatch.setattr(artifacts, "HF_HUB_OFFLINE", False)
        await release_snapshots(primary.candidate)
        assert {p.name for p in snapshots.iterdir()} == {previous, active}
    finally:
        await alias.delete()
        await primary.delete()
