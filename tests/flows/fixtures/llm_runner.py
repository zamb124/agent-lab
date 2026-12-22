"""Build a node with its real service clients, keeping scenario-specific tools local."""

from collections.abc import Sequence

from apps.flows.di import FlowsDi
from apps.flows.src.models import NodeConfig
from apps.flows.src.runtime.runners.base_runner import LlmNodeRunnerHost
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.tools.base import BaseTool
from apps.flows.src.tools.sandbox_tool import SandboxTool
from apps.flows.tools.builtin_catalog import builtin_tools
from core.clients.llm import LLMClient, MockLLM


def make_llm_runner(
    *,
    node_config: NodeConfig,
    di: FlowsDi,
    tools: Sequence[BaseTool] = (),
    llm: LLMClient | MockLLM | None = None,
    prompt: str = "",
    llm_node: LlmNodeRunnerHost | None = None,
) -> LlmNodeRunner:
    services = di.node_constructor
    bound = [
        di.tool_registry.require_builtin(tool.name)
        if isinstance(tool, SandboxTool) and builtin_tools().get(tool.name) is tool
        else tool
        for tool in tools
    ]
    return LlmNodeRunner(
        node_config=node_config,
        tools=bound,
        llm_node=llm_node,
        llm=llm,
        prompt=prompt,
        workflow_runtime=di.workflow_runtime,
        networkle_client=services.networkle_client,
        text_transform_service=services.text_transform_service,
        emitter_factory=services.emitter_factory,
        redis_client=services.redis_client,
        tool_registry=di.tool_registry,
        llm_runtime=services.llm_runtime,
        llm_models_service=services.llm_models_service,
        image_gen=services.image_gen,
    )
