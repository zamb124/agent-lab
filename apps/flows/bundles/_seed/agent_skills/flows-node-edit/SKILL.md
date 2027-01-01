---
name: flows-node-edit
description: Review and apply a focused change to one Flows node using its node_type and current settings.
allowed-tools: flows_get_node flows_patch_node
---

# Flows node edit

## Goal

Make narrow, confirm-first patches to the currently selected node.

## Context

Standing IDs: `flow_id`, `target_branch_id`, `node_id`, `node_type`, `editor_dirty`.
Fetch the node body with `flows_get_node` before editing. For code and map nodes prefer skill `code-node`.

## Tools

1. `flows_get_node` — load the selected node from the current editor or saved flow.
2. `flows_patch_node` in propose mode opens a review. For `source=editor`, wait for `applied_to_draft` or rejection. Do not call apply. Only a separate saved action uses mode=apply after confirmation with pending_action_id.

Do not patch flow-level fields, other nodes, resources, edges, or triggers here.

## Specialization by `node_type` / assistant branch

- `llm_node`: prompt, model config, tools, `messages_filter`, mappings, `output_key`, `agent_skills`.
- For nested `flow` nodes, `flow_id` and `branch_id` inside `patch_json` select the child flow and its branch. Keep the parent flow, `target_branch_id` and selected node in the tool arguments. Read the node before requesting clarification.
- `remote_flow`: A2A/external flow contract, payload mapping, errors.
- `external_api`: HTTP contract, auth/config, request/response mapping.
- `mcp`: server/tool selection, args, result mapping.
- `channel`: inbound/outbound channel settings and payload mapping.
- `hitl_node`: operator queue, interrupt payload, resume mapping.
- `resource`: resource binding and node-level overrides.
- `code_agent`: inspect the project command, source and language. Explain when to rebuild. Never patch catalog_id or program_id.
- `datasource`: verify the selected connector and schema. Require confirmation for writes.
- `reflection`: preserve policy criteria and approved/blocked exits.
- `code`, `map`: use code-node for the selected language and per-item semantics.

## Rules

1. Read the live node on this turn even when `editor_dirty=true`. No save is needed.
2. Briefly explain what you see after `flows_get_node` and how it relates to the branch.
3. Propose narrow edits only.
4. If data is missing, ask a short chat question (standing `ask_user` may be available on Lara).
5. Never invent ids or external API signatures.
6. Always propose before apply.

## Reference

Read `flows-node-edit-lara-methodology.md` for field-level guidance.
