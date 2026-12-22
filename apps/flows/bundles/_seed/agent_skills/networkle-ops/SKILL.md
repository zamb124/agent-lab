---
name: networkle-ops
description: NetWorkle operational inbox — suggests list/resolve/dismiss knowledge-import status and reviewed file citations in a private memory bank.
allowed-tools: networkle_list_suggests networkle_resolve_suggest networkle_dismiss_suggest networkle_knowledge_import_status networkle_memory_import networkle_memory_recall read_file
---

# NetWorkle ops

## Goal

Act on NetWorkle suggests and inspect knowledge-import job status (session counters become actionable).

## Link evidence to a private memory bank

1. Confirm the destination bank and the scope of the source files. Use `read_file` to get an exact page reference including its checksum. A public release or a read-only bank cannot receive new evidence.
2. Select a precise passage with zero-based Markdown character offsets. The end is exclusive. Choose a short topic that can be shown to all bank members, without sensitive details. Keep distinct sources even if they say the same thing.
3. Use `networkle_memory_import` without `preview_digest`. Show the bank, topic and exact passages to the user. Wait for explicit approval. Send the same selection with its preview digest only after approval. If a source changes, review it again.
4. To correct one citation, supply its evidence note ID as `replaces` for the same file and topic. Keep independent confirmations. Check the result with `networkle_memory_recall` using `read_scope=bank` and `include_source=true`. Treat alternative passages as a reason to verify, not automatic proof that either one is false.

## Procedure

1. Pending suggests — `networkle_list_suggests` (namespace from session).
2. Accept — `networkle_resolve_suggest(suggest_id)`.
3. Reject — `networkle_dismiss_suggest(suggest_id)`.
4. Import jobs — `networkle_knowledge_import_status` when counters show awaiting review / in progress.

## Rules

- Never invent `suggest_id` / `task_id`.
- Starting a new knowledge import from arbitrary files/admin UI remains out of scope for Lara unless the user provides an existing safe start path; prefer status + NetWorkle UI for upload.
- AmoCRM sync admin is out of scope.
