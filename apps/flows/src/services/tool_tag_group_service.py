"""Сбор tag→tools и LLM-описания групп для tool picker."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict

from apps.flows.src.models.tool_tag_group import (
    ToolTagGroup,
    ToolTagGroupDescribeResult,
    ToolTagGroupTickStats,
)
from apps.flows.tools.builtin_catalog import builtin_tools
from core.ai.providers import AICapability
from core.ai.requirements import AIRequestRequirements
from core.ai.resolver import resolve_ai_model
from core.ai.router_flow import ProxyTurn
from core.ai.runtime import LLMRuntime
from core.logging import get_logger
from core.utils.time import utcnow

logger = get_logger(__name__)

_DESCRIPTION_MAX_LEN = 120


class ToolTagGroupService:
    """Platform catalog описаний tag-групп + idle LLM refresh."""

    def __init__(self, llm_runtime: LLMRuntime) -> None:
        self._llm_runtime: LLMRuntime = llm_runtime

    async def describe_all_platform_tags(self, *, job_id: str) -> ToolTagGroupTickStats:
        if not job_id.strip():
            raise ValueError("Tool catalog requires a job ID")
        tools_by_tag = self._collect_builtin_tools_by_tag()
        updated = 0
        skipped = 0
        for tag in sorted(tools_by_tag.keys()):
            tools = tools_by_tag[tag]
            content_hash = self._content_hash(tools)
            existing = await ToolTagGroup.get(tag)
            if existing is not None and existing.content_hash == content_hash:
                skipped += 1
                continue
            described = await self._describe_tag_with_llm(
                tag=tag,
                tools=tools,
                request_id=json.dumps([job_id, tag, content_hash], separators=(",", ":")),
            )
            record = ToolTagGroup(
                tag=tag,
                description_ru=described.description_ru[:_DESCRIPTION_MAX_LEN],
                description_en=described.description_en[:_DESCRIPTION_MAX_LEN],
                content_hash=content_hash,
                updated_at=utcnow(),
            )
            _ = await ToolTagGroup.set(record)
            updated += 1
            logger.info(
                "tool_tag_group.described",
                tag=tag,
                tools_count=len(tools),
            )
        return ToolTagGroupTickStats(
            tags_total=len(tools_by_tag),
            tags_updated=updated,
            tags_skipped=skipped,
        )

    def _collect_builtin_tools_by_tag(self) -> dict[str, list[tuple[str, str]]]:
        by_tag: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for tool_id, raw_tool in builtin_tools().items():
            description = raw_tool.description
            for tag in raw_tool.get_tags():
                if tag.strip() == "":
                    raise ValueError(f"tool {tool_id} has empty tag")
                by_tag[tag].append((tool_id, description))
        return {tag: sorted(items, key=lambda pair: pair[0]) for tag, items in by_tag.items()}

    def _content_hash(self, tools: list[tuple[str, str]]) -> str:
        digest = hashlib.sha256()
        for tool_id, description in tools:
            digest.update(tool_id.encode("utf-8"))
            digest.update(b"\0")
            digest.update(description.encode("utf-8"))
            digest.update(b"\n")
        return digest.hexdigest()

    async def _describe_tag_with_llm(
        self,
        *,
        tag: str,
        tools: list[tuple[str, str]],
        request_id: str,
    ) -> ToolTagGroupDescribeResult:
        turn = ProxyTurn.for_system_job(kind="tool_catalog", resource_id="tool_tag_groups", request_id=request_id)
        resolved = resolve_ai_model(
            AICapability.LLM_CHAT,
            requirements=AIRequestRequirements(structured_output=True),
            include_platform_default=True,
            include_company_fallbacks=False,
        )
        if resolved is None:
            raise ValueError(
                "tool_tag_groups_describe: platform default for capability=llm_chat not configured"
            )
        llm = self._llm_runtime.client_from_ai_model(resolved)
        tools_block = "\n".join(
            f"- {tool_id}: {description}" if description else f"- {tool_id}"
            for tool_id, description in tools
        )
        prompt = (
            f"Tag group slug: {tag}\n"
            f"Tools in this group:\n{tools_block}\n"
            "Write one very short phrase describing what this tool group is for. "
            "No marketing. No lists. Max 120 characters each language. "
            "Return description_ru and description_en."
        )
        result = await llm.chat(prompt, response_model=ToolTagGroupDescribeResult, flow_turn=turn)
        if result.description_ru.strip() == "" or result.description_en.strip() == "":
            raise ValueError(f"empty LLM description for tag {tag!r}")
        return result
