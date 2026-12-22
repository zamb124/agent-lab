---
name: networkle-entities
description: Search, create, update, delete, merge NetWorkle entities; types; daily/period summaries; activity-task bridge; embed blocks.
depends_on: conversation-cards
allowed-tools: networkle_search_entities networkle_create_entity networkle_get_entity networkle_update_entity networkle_delete_entity networkle_merge_entities networkle_create_relationship networkle_list_entity_types networkle_daily_summary networkle_period_summary networkle_create_activity_task networkle_list_activity_tasks
---

# NetWorkle entities

## Goal

Work with NetWorkle graph entities (CRUD, merge, relationships create, types, summaries) and create NetWorkle activity tasks (pair with WorkItem).

## Procedure

1. Discover types — `networkle_list_entity_types` when the user is unsure about `entity_type` / `entity_subtype`.
2. Search — `networkle_search_entities`; set type filters only if the user asked; namespace from session.
3. Details — `networkle_get_entity` with a real `entity_id`.
4. Create — `networkle_create_entity` only with fields the user provided; never invent ids.
5. Update — `networkle_update_entity` with real `entity_id` and only changed fields.
6. Delete — `networkle_delete_entity` only after explicit user confirmation.
7. Merge — `networkle_merge_entities` with real survivor/source ids (survivor keeps `entity_id`).
8. Relationships create — `networkle_create_relationship`; list/delete/neighborhood — load parent `networkle-graph`.
9. Digests — `networkle_daily_summary` / `networkle_period_summary`.
10. Activity task — `networkle_create_activity_task` / `networkle_list_activity_tasks`; then load `work-items` for state/board/assignee.
11. Load `conversation-cards` when a visual summary helps.

## Rules

- Never invent `entity_id` / `work_item_id`.
- Work fields (priority/due/assignee/state/board) after create — only via Worktracker tools.
- After a successful tool call, briefly summarize; do not dump raw JSON.
