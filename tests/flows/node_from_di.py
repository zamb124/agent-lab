from apps.flows.src.runtime.nodes import BaseNode
from core.types import JsonObject


class NodeFromDi(BaseNode):
    def __init__(
        self,
        node_id: str,
        config: JsonObject | None = None,
        *,
        di,
    ) -> None:
        super().__init__(
            node_id,
            config,
            execution=di.node_constructor.execution_context,
            redis_client=di.redis_client,
        )
