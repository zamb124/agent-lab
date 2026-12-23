"""Тест выбирает класс ноды, зависимости поставляет сам Flows."""

from apps.flows.di import FlowsDi
from apps.flows.src.models import NodeConfig
from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.runtime.nodes import BaseNode
from core.ai.providers import LINNEX_LLM_FREE_MODEL, LINNEX_LLM_PROVIDER
from core.types import JsonObject, require_json_object


def free_node_llm(*, temperature: float = 0.2, max_tokens: int = 1024) -> JsonObject:
    """Persist the public Free choice. Only the runtime resolves it to the automatic pool."""
    config = NodeLLMConfig(
        provider=LINNEX_LLM_PROVIDER, model=LINNEX_LLM_FREE_MODEL,
        temperature=temperature, max_tokens=max_tokens,
    )
    return require_json_object(config.model_dump(mode="json", exclude_unset=True))


def runtime_node[N: BaseNode](di: FlowsDi, cls: type[N], node_id: str, config: JsonObject) -> N:
    if cls.node_type is None or "node_type" in config:
        raise ValueError("node_type must come from the concrete node class")
    node = di.node_constructor.build(
        cls, node_id, {"node_type": cls.node_type.value, **config},
        tool_registry=di.tool_registry, flow_factory=di.flow_factory,
    )
    assert isinstance(node, cls)
    return node


def configured_node[N: BaseNode](di: FlowsDi, cls: type[N], config: NodeConfig) -> N:
    if config.node_type != cls.node_type:
        raise ValueError("NodeConfig does not match the runtime node class")
    fields = config.model_dump(mode="json", exclude={"node_type"}, exclude_none=True)
    return runtime_node(di, cls, config.node_id, require_json_object(fields))
