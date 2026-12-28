"""Pin, verify and release exact model revisions for the placement worker."""

import asyncio
import fnmatch
import hashlib
import shutil
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from typing import Literal, Protocol, overload

import huggingface_hub
from huggingface_hub.constants import HF_HUB_CACHE, HF_HUB_OFFLINE
from huggingface_hub.errors import LocalEntryNotFoundError
from huggingface_hub.file_download import DryRunFileInfo

from core.config.models import InferenceChatModelEntry, InferenceInfraConfig, InferenceVADModelEntry
from core.imports import module_sdk
from core.logging import get_logger
from core.models.inference_model import InferenceModel
from core.types import JsonObject

logger = get_logger(__name__)


class SnapshotHub(Protocol):
    @overload
    def hf_hub_download(
        self, *, repo_id: str, revision: str, filename: str, local_files_only: bool, token: str | None,
    ) -> str: ...

    @overload
    def hf_hub_download(
        self, *, repo_id: str, revision: str, filename: str, dry_run: Literal[True], token: str | None,
    ) -> DryRunFileInfo: ...

    @overload
    def snapshot_download(
        self, *, repo_id: str, revision: str | None, token: str | None, ignore_patterns: list[str],
        dry_run: Literal[True],
    ) -> list[DryRunFileInfo]: ...

    @overload
    def snapshot_download(
        self, *, repo_id: str, revision: str | None, token: str | None, ignore_patterns: list[str],
        local_files_only: bool,
    ) -> str: ...


# The planner, installer and offline loader must agree on the files needed for execution.
SNAPSHOT_EXCLUSIONS = ["*.h5", "*.msgpack", "*.onnx", "*.gguf", ".gitattributes", "README.md"]
snapshot_hub = module_sdk(huggingface_hub, SnapshotHub)


def model_snapshot(repo_id: str, revision: str | None, *, offline: bool, token: str | None = None) -> str:
    return snapshot_hub.snapshot_download(
        repo_id=repo_id, revision=revision, token=token, ignore_patterns=SNAPSHOT_EXCLUSIONS, local_files_only=offline,
    )


class SnapshotSpaceError(MemoryError):
    """The model would consume the disk reserve."""


def _planned_revision(plan: list[DryRunFileInfo], free: int, reserve_mib: int) -> str:
    commits = {item.commit_hash for item in plan}
    if len(commits) != 1:
        raise ValueError("Expected a single artifact revision")
    remaining = free - reserve_mib * 1024**2
    for item in plan:
        if item.will_download:
            if item.file_size is None or item.file_size < 0:
                raise ValueError("Unknown download size")
            remaining -= item.file_size
    if remaining < 0:
        raise SnapshotSpaceError("Insufficient disk space for snapshot")
    return commits.pop()


def _download_snapshot(repo_id: str, revision: str | None, cfg: InferenceInfraConfig) -> tuple[Path, str]:
    plan = snapshot_hub.snapshot_download(
        repo_id=repo_id, revision=revision, token=cfg.hf_token, ignore_patterns=SNAPSHOT_EXCLUSIONS, dry_run=True,
    )
    cache = Path(HF_HUB_CACHE)
    cache.mkdir(parents=True, exist_ok=True)
    commit = _planned_revision(plan, shutil.disk_usage(cache).free, cfg.disk_reserve_mib)
    return Path(model_snapshot(repo_id, commit, offline=False, token=cfg.hf_token)), commit


def gguf_file(entry: InferenceChatModelEntry, download: InferenceInfraConfig | None = None) -> Path:
    return Path(snapshot_hub.hf_hub_download(
        repo_id=entry.hf_model_id, revision=entry.revision, filename=entry.filename,
        local_files_only=download is None, token=download.hf_token if download else None,
    ))


def _install_gguf(entry: InferenceChatModelEntry, cfg: InferenceInfraConfig) -> tuple[str, str]:
    try:
        path = gguf_file(entry)
    except LocalEntryNotFoundError:
        if HF_HUB_OFFLINE:
            raise
        cache = Path(HF_HUB_CACHE)
        cache.mkdir(parents=True, exist_ok=True)
        plan = snapshot_hub.hf_hub_download(
            repo_id=entry.hf_model_id, revision=entry.revision, filename=entry.filename, dry_run=True, token=cfg.hf_token,
        )
        commit = _planned_revision([plan], shutil.disk_usage(cache).free, cfg.disk_reserve_mib)
        if commit != entry.revision or plan.file_size != entry.size_bytes:
            raise ValueError("Unexpected GGUF revision or size")
        path = gguf_file(entry, cfg)
    if path.stat().st_size != entry.size_bytes:
        raise ValueError("Invalid GGUF size")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != entry.sha256:
            raise ValueError("Invalid GGUF checksum")
    return entry.revision, entry.sha256


def install_snapshot(row: InferenceModel, cfg: InferenceInfraConfig) -> tuple[str, str]:
    source = row.to_entry()
    if isinstance(source, InferenceChatModelEntry):
        if row.artifact_revision not in (None, source.revision) or row.artifact_digest not in (None, source.sha256):
            raise ValueError("GGUF artifact changed")
        return _install_gguf(source, cfg)
    if isinstance(source, InferenceVADModelEntry):
        if row.hf_model_id != "snakers4/silero-vad":
            raise ValueError("Unknown VAD engine")
        revision = version("silero-vad")
        checksum = hashlib.sha256(files("silero_vad.data").joinpath("silero_vad.onnx").read_bytes()).hexdigest()
        if (row.artifact_revision and row.artifact_revision != revision) or (
            row.artifact_digest and row.artifact_digest != checksum
        ):
            raise ValueError("Silero artifact changed")
        return revision, checksum
    revision = row.artifact_revision or source.revision
    # Verify an existing installation without a metadata request. On a new volume
    # only the exact pinned revision may be installed, then its digest must match.
    if HF_HUB_OFFLINE:
        path = Path(model_snapshot(row.hf_model_id, revision, offline=True))
    elif row.artifact_revision and row.artifact_digest:
        try:
            path = Path(model_snapshot(row.hf_model_id, row.artifact_revision, offline=True))
        except LocalEntryNotFoundError:
            logger.info("inference.snapshot.missing", model=row.api_model_id, revision=row.artifact_revision)
            path, revision = _download_snapshot(row.hf_model_id, row.artifact_revision, cfg)
    else:
        path, revision = _download_snapshot(row.hf_model_id, revision, cfg)
    if row.artifact_revision and revision != row.artifact_revision:
        raise ValueError("Pinned snapshot revision changed")
    if (row.artifact_revision or not HF_HUB_OFFLINE) and path.name != revision:
        raise ValueError("Snapshot revision changed")
    # Only the pinned download set proves the artifact. Excluded files are not
    # part of it: cache consumers may still fetch them into the same snapshot.
    digest = hashlib.sha256()
    for file in sorted(path.rglob("*")):
        relative = file.relative_to(path).as_posix()
        if not file.is_file() or any(fnmatch.fnmatch(relative, pattern) for pattern in SNAPSHOT_EXCLUSIONS):
            continue
        digest.update(relative.encode() + b"\0")
        with file.open("rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    checksum = digest.hexdigest()
    if row.artifact_digest and row.artifact_digest != checksum:
        raise ValueError("Artifact changed")
    return path.name, checksum


def _purge(revisions: set[tuple[str, str]]) -> None:
    cache = huggingface_hub.scan_cache_dir(cache_dir=HF_HUB_CACHE)
    # Hub deletion selects by commit alone, even across repositories and types.
    owners: dict[str, set[tuple[str, str]]] = {}
    for repo in cache.repos:
        for rev in repo.revisions:
            owners.setdefault(rev.commit_hash, set()).add((repo.repo_type, repo.repo_id))
    commits = [rev for source, rev in revisions if owners.get(rev) == {("model", source)}]
    if commits:
        cache.delete_revisions(*commits).execute()


async def release_snapshots(*retired: JsonObject | None, removing: str | None = None) -> None:
    """Recheck ownership after draining. Offline snapshots are the installation source."""
    if HF_HUB_OFFLINE:
        return
    revisions = {
        (source, revision)
        for profile in retired
        if profile and isinstance(source := profile.get("hf_model_id"), str)
        and isinstance(revision := profile.get("artifact_revision"), str) and len(revision) == 40
    }
    if not revisions:
        return
    used = {
        (profile.get("hf_model_id"), profile.get("artifact_revision"))
        for row in await InferenceModel.list_by_created_at_desc()
        if row.model_id != removing and row.status != "deleted"
        for profile in (row.profile(), row.previous, row.candidate if row.candidate_status != "failed" else None)
        if profile
    }
    unused = {pair for pair in revisions if pair not in used and (pair[0], None) not in used}
    if unused:
        await asyncio.to_thread(_purge, unused)
