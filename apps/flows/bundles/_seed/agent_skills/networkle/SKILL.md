---
name: networkle
description: NetWorkle domain — entities, notes, graph, suggests, activity tasks, and files. Load when the user works with NetWorkle, people, organizations, notes, or NetWorkle daily context.
depends_on: networkle-entities networkle-notes networkle-graph networkle-ops work-items document-workspace team-directory
---

# NetWorkle

## Goal

Operate NetWorkle from Lara. Prefer this skill when the entry focus is NetWorkle; available from any Lara entry.

## Procedure

1. Load `networkle-entities` for entity CRUD, merge, types, summaries, activity-task create/list, embed blocks.
2. Load `networkle-notes` for note create/analyze/apply/discard and note listing.
3. Load `networkle-graph` for relationship list/delete/types and neighborhood/path.
4. Load `networkle-ops` for suggests, knowledge-import status and reviewing file references for private memory banks.
5. Load `work-items` after creating a NetWorkle activity task — work fields live on WorkItem.
6. Load `document-workspace` for files/attachments; `team-directory` for assignees/members.
7. Use session variables (`user_*`, `company_*`, `active_namespace`, `networkle_lara_summary_json`) — do not re-ask for JWT identity.
8. Answer in the user's interface language (`interface_language_code` / `interface_language_name`).

## Capability boundary

AmoCRM admin, grants/access-requests, entity-type/template authoring, graph 3d/mindmap chrome — no Lara operational tools; explain the NetWorkle UI path.

## Naming

- NetWorkle node id is `entity_id` (notes: same id as `note_id`).
- Activity work id is `work_item_id` (kind `networkle_activity`) — not a duplicate of `entity_id`.
- Suggest id is `suggest_id`. Relationship id is `relationship_id`.

## Reference

Read `networkle-lara-methodology.md` for the intent→tool matrix and note AI lifecycle.
