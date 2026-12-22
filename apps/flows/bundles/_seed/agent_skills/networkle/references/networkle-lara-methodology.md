# NetWorkle employee methodology

## Context first

Prefer IDs from NetWorkle UI / Lara session:

1. `namespace` — `active_namespace` (do not invent `default`).
2. `entity_id` / `note_id` — from search/list/get or UI; never invent.
3. `work_item_id` — from `networkle_create_activity_task` / `networkle_list_activity_tasks` response; work mutations go through `work-items`.
4. Session counters (`networkle_lara_summary_json`, draft/import flags) — hints only; act via tools.

## Scenario matrix

| Intent | Chain |
|---|---|
| Find person/org/note | `networkle_search_entities` → `networkle_get_entity` |
| Create entity | `networkle_list_entity_types` (if unsure) → `networkle_create_entity` |
| Fix / rename entity | `networkle_get_entity` → `networkle_update_entity` |
| Remove entity | `networkle_delete_entity` (confirm with user) |
| Merge duplicates | `networkle_merge_entities(survivor, source)` |
| Create note (confirm-first) | `networkle_create_note(mode=propose)` → user confirm → `mode=apply` |
| Analyze note | ask user → `networkle_analyze_note_text` |
| Apply AI draft | `networkle_apply_analysis_draft(note_id)` |
| Discard AI draft | `networkle_discard_analysis_draft(note_id)` |
| Notes for a day / range | `networkle_list_notes(date_from, date_to?)` |
| Create + analyze immediately | `networkle_create_note_and_analyze` only if user asked both |
| Link two entities | `networkle_create_relationship` |
| List / delete links | load `networkle-graph` → `networkle_list_relationships` / `networkle_delete_relationship` |
| Neighborhood / path | `networkle_entity_related` / `networkle_shortest_path` |
| Relationship type catalog | `networkle_list_relationship_types` |
| Day digest | `networkle_daily_summary` |
| Period digest | `networkle_period_summary` |
| Pending suggests | load `networkle-ops` → `networkle_list_suggests` → resolve/dismiss |
| Knowledge import status | `networkle_knowledge_import_status` |
| NetWorkle activity task | `networkle_create_activity_task` → then `work_item_*` via `work-items` |
| Assignees / members | load `team-directory` → `team_resolve_user` |
| Attachments / files | load `document-workspace` |

## Note AI lifecycle

1. `networkle_create_note` (propose → apply) creates the note.
2. Ask whether to run analysis; never call `networkle_analyze_note_text` without consent.
3. Analyze writes `ai_analysis_draft` — **not** graph mutations.
4. User reviews → `networkle_apply_analysis_draft` **or** `networkle_discard_analysis_draft`.
5. Analyze ≠ apply. Session counter `networkle_notes_analysis_draft_not_applied` means apply/discard is still needed.

## Tasks: NetWorkle node vs WorkItem

| Concept | Id | Tools |
|---|---|---|
| Graph node `entity_type=task` | `entity_id` | created via `networkle_create_activity_task` |
| Work semantics (state/board/assignee) | `work_item_id` | `work_item_get` / `update` / `complete` / `move` / … |

Do not invent a second NetWorkle kanban tool pack. After create, load `work-items` for work mutations.

## Boundaries (no operational tools)

- AmoCRM / namespace integration admin (OAuth, sync jobs).
- Grants / access-requests deep share flows.
- Entity-type / template / namespace authoring admin.
- Graph 3d / mindmap chrome, voice dictation UI.
- Bulk export / aggregate admin.

Explain the NetWorkle UI path; do not claim execution.

## Anti-patterns

- Inventing `entity_id` / `note_id` / `suggest_id` / `relationship_id` / `work_item_id`.
- Treating analyze success as apply.
- Using NetWorkle tools for WorkItem board/state fields.
- Calling tools that are not unlocked after `load_agent_skill`.
