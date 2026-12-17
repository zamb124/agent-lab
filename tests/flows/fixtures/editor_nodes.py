"""Сценарии изменения параметров в редакторе Lara."""

from core.types import require_json_object
from tests.flows.fixtures.dataflow_graphs import MINIMAL_NODE_CONFIGS
from tests.ui.e2e.flows_e2e_helpers import flows_llm_with_reflection_payload


def editor_scenario(kind: str, flow_id: str) -> tuple[list[dict[str, object]], dict[str, object]]:
    changes: dict[str, dict[str, object]] = {
        "llm_node": {"prompt": "Отвечай по-русски."},
        "code": {"code": "async def run(args, state):\n    return {'status': 'ready'}\n"},
        "map": {"max_concurrency": 3},
        "flow": {"branch_id": "review"},
        "remote_flow": {"url": "https://example.test/agent"},
        "code_agent": {"invoke_argv": ["python3", "entry.py"]},
        "external_api": {"method": "POST"},
        "mcp": {"tool_name": "lookup"},
        "datasource": {"sql": "SELECT 42"},
        "channel": {"channel_config": {"parse_mode": "HTML"}},
        "hitl_node": {"work_queue_slug": "review"},
        "resource": {"description": "Сведения о заказах"},
    }
    config = (
        {"node_type": "map", "language": "python", "code": "async def run(args, state):\n    return args['item']\n"}
        if kind == "map" else MINIMAL_NODE_CONFIGS[kind]
    )
    step: dict[str, object] = {"name": "Original", **config}
    graph_nodes = {"step": step}
    body: dict[str, object] = {
        "flow_id": flow_id, "name": flow_id, "nodes": graph_nodes,
        "entry": "step", "edges": [{"from_node": "step", "to_node": None}],
    }
    if kind == "reflection":
        body = flows_llm_with_reflection_payload(flow_id, name=flow_id, prompt="Respond", reflection_node_id="step")
        reflection = require_json_object(require_json_object(body["nodes"])["step"])
        policy = require_json_object(reflection["critic_policy"])
        changes[kind] = {"critic_policy": {**policy, "instruction": "Check evidence"}}
    if kind == "resource":
        graph_nodes["agent"] = {**MINIMAL_NODE_CONFIGS["llm_node"], "pos_x": 420, "pos_y": 120}
        body.update(entry="agent", edges=[])
    graphs: list[dict[str, object]] = []
    if kind == "flow":
        child = f"{flow_id}_child"
        nodes = {"agent": MINIMAL_NODE_CONFIGS["llm_node"]}
        graphs.append({
            "flow_id": child, "name": child, "nodes": nodes, "entry": "agent", "edges": [],
            "branches": {"review": {"name": "Review", "nodes": nodes}},
        })
        step["flow_id"] = child
    graphs.append(body)
    return graphs, changes[kind]
