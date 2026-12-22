---
name: networkle-notes
description: List NetWorkle notes and run the note AI lifecycle — create (confirm-first), analyze, apply or discard analysis draft.
allowed-tools: networkle_search_entities networkle_get_entity networkle_list_entity_types networkle_list_notes networkle_create_note networkle_analyze_note_text networkle_apply_analysis_draft networkle_discard_analysis_draft networkle_create_note_and_analyze
---

# NetWorkle notes

## Goal

Find NetWorkle entities and capture structured notes with AI analysis draft lifecycle (Lara NetWorkle).

## Procedure

1. Discover types — `networkle_list_entity_types` if unsure.
2. Find entities — `networkle_search_entities`, then `networkle_get_entity`.
3. List notes — `networkle_list_notes` with `date_from` / optional `date_to` (YYYY-MM-DD).
4. New note — `networkle_create_note` confirm-first: `mode=propose` → user confirm → `mode=apply` with `pending_action_id`.
5. After create, ask via chat whether to run AI analysis; do not analyze without confirmation.
6. Analyze — `networkle_analyze_note_text(note_id)` writes draft only.
7. Close the loop — `networkle_apply_analysis_draft` **or** `networkle_discard_analysis_draft`.
8. Create + analyze in one step — `networkle_create_note_and_analyze` only when the user explicitly asks both.

## Rules

- Never invent `entity_id` / `note_id`.
- Analyze ≠ apply. Draft counters in session require apply or discard.
- Do not call `networkle_analyze_note_text` right after create unless the user agreed.
- Confirm-first: `assistant:action_previewed` → user confirm → apply.
- After a successful tool, briefly summarize; do not dump full JSON.
