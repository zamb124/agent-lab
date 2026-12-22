"""Fresh Flows payloads for tests that create resources via the public API."""

from core.types import JsonObject


def dialog_graph(*, name: str, flow_id: str, prompt: str = "hi") -> JsonObject:
    """A real flow for ownership and embedding. Saving it requires no code compilation."""
    return {
        "flow_id": flow_id,
        "name": name,
        "entry": "main",
        "nodes": {"main": {"node_type": "llm_node", "prompt": prompt}},
        "edges": [],
    }


def echo_graph(*, name: str, flow_id: str) -> JsonObject:
    return {
        "flow_id": flow_id,
        "name": name,
        "entry": "echo",
        "nodes": {
            "echo": {
                "node_type": "code",
                "code": (
                    "async def run(args, state):\n    state['answer'] = '42'\n    return state\n"
                ),
            }
        },
        "edges": [{"from_node": "echo", "to_node": None}],
    }


def response_graph(flow_id: str, code: str) -> JsonObject:
    return {
        "flow_id": flow_id,
        "name": flow_id,
        "entry": "main",
        "nodes": {"main": {"node_type": "code", "language": "python", "code": code}},
        "edges": [{"from_node": "main", "to_node": None}],
    }


def scheduled_identity_graph(flow_id: str, label: str) -> JsonObject:
    """Проверяет через Sandbox компанию, инициатора и привязку обычной переменной."""
    graph = response_graph(
        flow_id,
        (
            "def run(args, state):\n"
            "    fields = state['variables']\n"
            "    state['response'] = '/'.join([fields['company_id'], fields['user_id'], fields['label']])\n"
            "    return state\n"
        ),
    )
    graph["variables"] = {"label": f"@var:{label}"}
    return graph
