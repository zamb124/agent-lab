"""Idempotent seed Agent Skills for Lara / platform assistant (self-contained tool programs)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from apps.flows.src.models.agent_skill import (
    AgentSkill,
    parse_skill_md,
)
from core.files.create_spec import FileCreateSpec
from core.files.file_ref import FileRef, stored_file_ref
from core.files.service import FilesService
from core.logging import get_logger

logger = get_logger(__name__)

_SEED_ROOT = (
    Path(__file__).resolve().parent.parent.parent / "bundles" / "_seed" / "agent_skills"
)

LARA_PLATFORM_SKILL_ROOTS: tuple[str, ...] = (
    "console-platform",
    "networkle",
    "flows-platform",
    "flows-code",
    "sync-platform",
    "documents-platform",
    "wiki-platform",
    "worktracker-platform",
    "inference-platform",
    "docs-knowledge",
    "platform-workspace",
    "business-services",
    "desktop-workspace",
)

# Seed order: depends_on targets before parents that list them.
PLATFORM_ASSISTANT_SEED_SKILL_IDS: tuple[str, ...] = (
    "docx-templates",
    "document-workspace",
    "documents-catalog",
    "diagrams-viz",
    "knowledge-rag",
    "web-research",
    "google-sheets",
    "mail-workspace",
    "warehouse-operations",
    "google-docs",
    "company-data",
    "company-files",
    "image-workspace",
    "regional-sources",
    "business-services",
    "conversation-cards",
    "networkle-notes",
    "networkle-entities",
    "networkle-graph",
    "networkle-ops",
    "team-directory",
    "sync-messaging",
    "sync-channels",
    "sync-threads",
    "work-tracking",
    "work-items",
    "work-queues",
    "work-boards",
    "desktop-workspace",
    "wiki-pages",
    "wiki-access",
    "wiki-discovery",
    "agent-planning",
    "flows-editor",
    "flows-node-edit",
    "code-node",
    "llm-node-config",
    "flows-code",
    "flows-platform",
    "docs-knowledge",
    "networkle",
    "platform-workspace",
    "console-platform",
    "sync-platform",
    "documents-platform",
    "wiki-platform",
    "worktracker-platform",
    "inference-platform",
)


async def seed_platform_assistant_skills(
    files_service: FilesService,
    company_id: str,
) -> int:
    """Install missing skills once and return the number created under the company lock."""
    if not _SEED_ROOT.is_dir():
        raise FileNotFoundError(f"Agent skills seed root missing: {_SEED_ROOT}")

    seeded = 0
    async with AgentSkill.seed_catalog(company_id, PLATFORM_ASSISTANT_SEED_SKILL_IDS) as installed:
        for skill_id in PLATFORM_ASSISTANT_SEED_SKILL_IDS:
            if skill_id in installed:
                continue
            await install_platform_skill(files_service, skill_id, None)
            seeded += 1

    logger.info(
        "platform_assistant_skills_seeded",
        company_id=company_id,
        count=seeded,
    )
    return seeded


def read_platform_skill(directory: Path) -> AgentSkill:
    """Parse the same named skill for installation and for deployment comparisons."""
    skill = parse_skill_md((directory / "SKILL.md").read_text(encoding="utf-8"))
    if skill.agent_skill_id != directory.name:
        raise ValueError(f"Skill {skill.agent_skill_id} does not match directory {directory.name}")
    return skill


async def install_platform_skill(
    files_service: FilesService, skill_id: str, existing: AgentSkill | None,
) -> None:
    """Установка одного навыка внутри AgentSkill.seed_catalog."""
    if skill_id not in PLATFORM_ASSISTANT_SEED_SKILL_IDS:
        raise ValueError("Unknown platform skill")
    skill_dir = _SEED_ROOT / skill_id
    skill = read_platform_skill(skill_dir)
    skill.references = await _resolve_reference_files(
        files_service,
        skill_dir / "references",
        existing_references=existing.references if existing is not None else [],
    )
    _ = await AgentSkill.set(skill)


async def _resolve_reference_files(
    files_service: FilesService,
    references_dir: Path,
    *,
    existing_references: list[FileRef],
) -> list[FileRef]:
    if not references_dir.is_dir():
        return []
    by_name = {
        ref.original_name: ref
        for ref in existing_references
        if ref.original_name and ref.file_id
    }
    refs: list[FileRef] = []
    for path in sorted(references_dir.glob("*.md")):
        reused = by_name.get(path.name)
        payload = path.read_bytes()
        if reused and reused.file_id:
            record = await files_service.get_optional(reused.file_id)
            if record and record.checksum == hashlib.sha256(payload).hexdigest():
                refs.append(stored_file_ref(record))
                continue
        record = await files_service.create(
            FileCreateSpec.model_validate(
                {
                    "source_kind": "platform_auxiliary",
                    "source_ref": {},
                    "retention": {"kind": "platform_default"},
                    "post_create": {"is_public": True},
                }
            ),
            payload,
            original_name=path.name,
            content_type="text/markdown",
        )
        refs.append(stored_file_ref(record))
    return refs


__all__ = [
    "LARA_PLATFORM_SKILL_ROOTS",
    "PLATFORM_ASSISTANT_SEED_SKILL_IDS",
    "install_platform_skill",
    "read_platform_skill",
    "seed_platform_assistant_skills",
]
