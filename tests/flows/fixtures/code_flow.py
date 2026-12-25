"""Publish versions of one isolated graph and execute each in a fresh durable session."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import pairwise
from textwrap import dedent, indent
from typing import TYPE_CHECKING

from apps.flows.di import FlowsDi
from apps.flows.src.models import BranchConfig, Edge, FlowConfig
from apps.flows.src.runtime.nodes import CodeNode
from apps.flows.src.state import ExecutionState
from core.types import JsonObject, JsonValue
from tests.flows._flow_versions import save_flow_version
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.nodes import runtime_node
from tests.flows.fixtures.state import workflow_state

if TYPE_CHECKING:
    from tests.fixtures.datasources import CustomerDatasource


def runtime_code_node(di: FlowsDi, node_id: str, config: JsonObject) -> CodeNode:
    return runtime_node(di, CodeNode, node_id, config)


def code_node(body: str) -> JsonObject:
    source = indent(dedent(body).strip(), "    ")
    return {
        "node_type": "code",
        "code": f"async def run(args, state):\n{source}\n    return state\n",
    }


def code_branch(name: str, entry: str, *inputs: str, code: str) -> BranchConfig:
    """Expose selected state fields to one terminal code node."""
    return BranchConfig(
        name=name,
        entry=entry,
        nodes={entry: {
            "node_type": "code",
            "input_mapping": {field: f"@state:{field}" for field in inputs},
            "code": code,
        }},
        edges=[Edge(from_node=entry, to_node=None)],
    )


def pipeline_links(steps: Mapping[str, str]) -> list[JsonObject]:
    if not steps:
        raise ValueError("A pipeline needs at least one step")
    return [{"from_node": start, "to_node": end} for start, end in pairwise(steps)]


def code_pipeline(flow_id: str, **steps: str) -> FlowConfig:
    links = pipeline_links(steps)
    return code_graph(flow_id, next(iter(steps)), steps, links)


def parallel_variables(source: CustomerDatasource) -> JsonObject:
    """One disposable table per test. Row 1 belongs to the datasource fixture."""
    return {
        # VM clocks can differ even when all branches reach the same barrier.
        "arrival_clock": "SELECT CAST(EXTRACT(EPOCH FROM clock_timestamp()) * 1000000 AS BIGINT) AS stamp",
        "arrival_source": source.datasource_id,
        "arrival_insert": source.insert_sql,
        "arrival_query": f"SELECT id FROM {source.qualified_table} WHERE id > 1 ORDER BY id",
    }


def parallel_clock(target: str) -> str:
    """Timestamp an event on the same customer Postgres clock across all VMs."""
    return dedent(f"""
        clock = await db.query(datasource_id=state['variables']['arrival_source'],
                               sql=state['variables']['arrival_clock'], params={{}})
        {target} = clock['rows'][0]['stamp']
    """)


def parallel_window(index: int) -> str:
    """Guest code: nobody may finish before all three guests have actually started."""
    return parallel_clock("started_at") + dedent(f"""
        import asyncio
        config = state['variables']
        source = config['arrival_source']
        await db.execute(datasource_id=source, sql=config['arrival_insert'],
                         params={{'id': {index + 2}, 'name': 'guest-{index}'}})
        async with asyncio.timeout(20):
            while True:
                result = await db.query(datasource_id=source, sql=config['arrival_query'], params={{}})
                if [row['id'] for row in result['rows']] == [2, 3, 4]:
                    break
                await asyncio.sleep(0.1)
    """) + parallel_clock("finished_at")


def fanout_graph(
    flow_id: str, *, start: str, branches: Mapping[str, str], final: str, variables: JsonObject | None = None,
) -> FlowConfig:
    if len(branches) < 2 or {"start", "final"}.intersection(branches):
        raise ValueError("Supply at least two distinct branches outside start and final")
    links: list[JsonObject] = [
        {"from_node": source, "to_node": target}
        for name in branches for source, target in (("start", name), (name, "final"))
    ]
    return code_graph(flow_id, "start", {"start": start, **branches, "final": final}, links, join="final", variables=variables)


def code_graph(
    flow_id: str, entry: str, steps: Mapping[str, str], links: list[JsonObject], *,
    variables: JsonObject | None = None, join: str | None = None,
) -> FlowConfig:
    sources = {link["from_node"] for link in links if isinstance(link["from_node"], str)}
    terminals = [{"from_node": name, "to_node": None} for name in steps if name not in sources]
    nodes = {name: code_node(body) for name, body in steps.items()}
    if join is not None:
        nodes[join]["incoming_policy"] = "all"
    return FlowConfig.model_validate(
        {
            "flow_id": flow_id,
            "name": "Test",
            "entry": entry,
            "nodes": nodes,
            "edges": [*links, *terminals],
            "variables": variables or {},
        }
    )


@dataclass(frozen=True, slots=True)
class CodeFlow:
    di: FlowsDi
    flow_id: str

    async def pipeline(
        self,
        steps: Mapping[str, str],
        *,
        variables: JsonObject | None = None,
        content: str | None = None,
    ) -> ExecutionState:
        links = pipeline_links(steps)
        return await self._run(
            next(iter(steps)), steps, links, variables=variables, content=content
        )

    async def start_at(self, entry: str, steps: Mapping[str, str]) -> ExecutionState:
        """Independent terminal nodes. Only the selected entry executes."""
        if entry not in steps:
            raise ValueError(f"Unknown entry: {entry}")
        return await self._run(entry, steps, [])

    async def route(
        self,
        entry: str,
        classifier: str,
        destinations: Mapping[str, tuple[str, str]],
        *,
        content: str | None = None,
        **fields: JsonValue,
    ) -> ExecutionState:
        """Map each route value to its terminal node and result."""
        steps = {entry: classifier}
        links: list[JsonObject] = []
        for value, (node, result) in destinations.items():
            if node in steps:
                raise ValueError(f"Duplicate route node: {node}")
            steps[node] = f"state['result'] = {result!r}"
            links.append(
                {
                    "from_node": entry,
                    "to_node": node,
                    "condition": {
                        "type": "simple",
                        "variable": "route",
                        "operator": "==",
                        "value": value,
                    },
                }
            )
        return await self._run(entry, steps, links, content=content, fields=fields)

    async def _run(
        self,
        entry: str,
        steps: Mapping[str, str],
        links: list[JsonObject],
        *,
        variables: JsonObject | None = None,
        content: str | None = None,
        fields: JsonObject | None = None,
    ) -> ExecutionState:
        config = code_graph(self.flow_id, entry, steps, links, variables=variables)
        _ = await save_flow_version(config)
        flow = await self.di.flow_factory.get_flow(
            self.flow_id, tool_registry=self.di.tool_registry
        )
        state = workflow_state(flow_id=self.flow_id, content=content, state_fields=fields)
        return await run_flow(di=self.di, flow=flow, state=state)
