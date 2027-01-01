"""Runtime host for progressive Agent Skill load inside LlmNodeRunner."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from apps.flows.src.models.agent_skill import AgentSkill, AgentSkillIndexEntry
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.tools.base import BaseTool, sanitize_tool_name
from apps.flows.src.tools.code_tool import CodeTool
from core.llm_context.models import LLMContextBlock


@dataclass
class AgentSkillRuntimeHost:
    """Mutable session state for skills attached to one llm_node run."""

    attached_ids: frozenset[str]
    index_entries: tuple[AgentSkillIndexEntry, ...]
    loaded_depths: dict[str, int] = field(default_factory=dict)
    context_blocks: list[LLMContextBlock] = field(default_factory=list)
    pending_tool_refs: list[ToolReference] = field(default_factory=list)
    loaded_skills: dict[str, AgentSkill] = field(default_factory=dict)

    def ensure_index_block(self) -> None:
        if any(block.stable_key == "agent_skills.index" for block in self.context_blocks):
            return
        if not self.index_entries:
            return
        lines = [
            "Available Agent Skills (call load_agent_skill to activate full instructions):",
        ]
        for entry in self.index_entries:
            lines.append(
                f"- {entry.agent_skill_id} ({entry.name}): {entry.description}"
            )
        self.context_blocks.append(
            LLMContextBlock(
                kind="skill",
                budget_scope="skill",
                role="system",
                content="\n".join(lines),
                stable_key="agent_skills.index",
                priority=40,
                required=True,
                provenance={"source": "agent_skills", "tier": "index"},
            )
        )


_AGENT_SKILL_RUNTIME_HOST: ContextVar[AgentSkillRuntimeHost | None] = ContextVar(
    "flows_agent_skill_runtime_host",
    default=None,
)


def get_agent_skill_runtime_host() -> AgentSkillRuntimeHost | None:
    return _AGENT_SKILL_RUNTIME_HOST.get()


def require_agent_skill_runtime_host() -> AgentSkillRuntimeHost:
    host = _AGENT_SKILL_RUNTIME_HOST.get()
    if host is None:
        raise RuntimeError("AgentSkillRuntimeHost is not active for this tool call")
    return host


@contextmanager
def agent_skill_runtime_host_scope(
    host: AgentSkillRuntimeHost,
) -> Generator[AgentSkillRuntimeHost, None, None]:
    token = _AGENT_SKILL_RUNTIME_HOST.set(host)
    try:
        yield host
    finally:
        _AGENT_SKILL_RUNTIME_HOST.reset(token)


def union_loaded_agent_skill_ids(
    left: dict[str, list[str]],
    right: dict[str, list[str]],
) -> dict[str, list[str]]:
    """Склеивает списки load по node_id, сохраняя порядок и не повторяя id."""
    merged = {node_id: list(skill_ids) for node_id, skill_ids in left.items()}
    for node_id, skill_ids in right.items():
        current = list(merged.get(node_id, []))
        for skill_id in skill_ids:
            if skill_id not in current:
                current.append(skill_id)
        merged[node_id] = current
    return merged


def merge_tools_by_name(existing: list[BaseTool], incoming_tools: list[BaseTool]) -> list[BaseTool]:
    """Merge identical activations without letting ordering choose between programs."""
    known: dict[str, BaseTool] = {}
    for tool in (*existing, *incoming_tools):
        name = sanitize_tool_name(tool.name)
        current = known.get(name)
        if current is None:
            known[name] = tool
        elif current.name != tool.name or (
            isinstance(tool, CodeTool) and not tool.same_program(current)
        ) or (isinstance(current, CodeTool) and not isinstance(tool, CodeTool)):
            raise ValueError(f"Conflicting skill tool name {name!r}")
    return list(known.values())


__all__ = [
    "AgentSkillRuntimeHost",
    "agent_skill_runtime_host_scope",
    "get_agent_skill_runtime_host",
    "merge_tools_by_name",
    "union_loaded_agent_skill_ids",
    "require_agent_skill_runtime_host",
]
