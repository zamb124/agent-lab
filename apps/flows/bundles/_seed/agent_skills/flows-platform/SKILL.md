---
name: flows-platform
description: Choose an agent design pattern for a business outcome, plan a new Flow, or edit an existing graph. Covers branches, nodes and confirm-first patches in Flows Builder.
depends_on: flows-editor flows-code
---

# Flows platform

## Goal

Help users build and edit Flows: graphs, branches, nodes, mappings, confirm-first Lara patches.

## How Flows work (brief)

Flow = `FlowConfig` with `entry`, `nodes`, `edges`, `variables`, `resources`, `triggers`, `speech`. Branch is a graph variant inside `flow_id` (UI `base` = API `default`). Execution walks waves of nodes; joins use `incoming_policy` any/all. State is `ExecutionState`. Node types include `llm_node`, `code`, `flow`, `remote_flow`, `external_api`, `mcp`, `channel`, `hitl_node`, `resource`.

## Choosing an agent pattern

Respect an explicit request for a blank canvas. Skip template recommendations and automatic graph changes. Check whether the current editor supports a truly empty draft before giving instructions. A graph with Start and End already contains two nodes.

When a user describes an outcome or asks for a template, read `flows-agent-patterns.md` via `read_agent_skill_reference` with `agent_skill_id=flows-platform` and `original_name` from the loaded references. Recommend the simplest fit in the user's language. Explain the result, required input and first check. A design example does not imply an installed bundle or a connected account.

Design for both Web and Linnex Desktop. Prefer a platform document for cross-device work. For document edits distinguish a one-time change to the selected result from changing future runs. Check available capabilities, permissions and the selected revision before making a proposal.

Separate advice from changes. For a proposed edit, load the appropriate skill and check its tool contract. If the operation is unavailable, identify the exact manual step. Never report an unexecuted edit or run as complete.

## Editing an existing flow

1. Load `flows-editor` for live interface page/block tools, point-fetch/patch/embed tools and confirm-first lifecycle.
2. Load `flows-code` (then its children) for code / llm_node / typed node helpers.
3. Standing variables are IDs only (`flow_id`, `node_id`, …). Fetch bodies via `flows_get_node` / `flows_list_nodes`.
4. Answer in the user's interface language.

## Cross-domain

If the user asks about NetWorkle CRM, docs, files, viz, or work items — load the matching Tier-1 domain skill (`networkle`, `docs-knowledge`, `platform-workspace`, …).

## Reference

Read `flows-platform-lara-methodology.md` for the Flows Builder procedure and editor context.
