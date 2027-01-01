---
name: code-node
description: Edit Flows code and map nodes with Sandbox SDK contracts. Use when helping with node source, mappings, or execution errors.
allowed-tools: flows_get_node flows_list_nodes flows_patch_node
---

# Code node

## Goal

Help with Flows `code` and `map` nodes: source, mappings, branch code siblings, isolated runners, capabilities.

## Context

Standing IDs: `flow_id`, `target_branch_id`, `node_id`, `node_type`, `editor_dirty`.
Use target_branch_id as branch_id. For map preserve the per-item contract, concurrency and error policy.
Fetch bodies with tools:
- `flows_get_node` — selected code node (`code`, `language`, schemas, mappings) and sdk.namespaces. Request the needed sdk_namespace before using a method. Follow sdk.methods for this language.
- `flows_list_nodes` — sibling index when relationships matter (no code bodies).

## Runtime contract

Flows submits user code through `RemoteSandboxRunner` and `SandboxClient`. Sandbox runs it with the SDK for the selected language. Use the documented capability namespaces. Never suggest in-process `exec`/`eval`, `apps.*` or `core.*` imports, or mock fallbacks.

The selected entrypoint takes (args, state). Without an explicit entrypoint declare it first, before helpers. Preserve unrelated lines and show a sample input with its expected output.

## Tool

`flows_patch_node` in propose mode opens a review. For `source=editor`, wait for `applied_to_draft` or rejection. Do not call apply. Only a separate saved action uses mode=apply after confirmation with pending_action_id.

## Rules

1. Read the live node on this turn even when `editor_dirty=true`. No save is needed.
2. Explain the selected code node after `flows_get_node` first.
3. Prefer narrow patches: async/await, explicit return, mappings, capabilities, join/dataflow issues.
4. Ask short clarifying questions in chat when needed.
5. Never invent signatures, local files, or platform imports.
6. On execution errors, use the structured error payload fields when available.

## Reference

Read `code-node-lara-methodology.md` for entrypoints, state, capabilities and diagnostics.
