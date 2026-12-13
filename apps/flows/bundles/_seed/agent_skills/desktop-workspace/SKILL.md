---
name: desktop-workspace
description: Work on the user's own computer through Linnex Agent — list, search, read, write, edit, move files in the user's workspace folder, run shell commands, and combine them with platform superpowers (documents, RAG, WorkItems). Load whenever the task touches files or projects on the user's machine.
allowed-tools: local_list_dir local_glob local_grep local_read local_write local_edit local_mkdir local_move local_delete local_shell local_upload_file local_download_file
depends_on: document-workspace work-tracking
---

# Desktop workspace

## Goal

Act inside the user's real workspace folder on their computer — safely, transparently, and combined with platform capabilities no local tool can match.

## Mental model

1. Local tools run on the user's computer through the Linnex Agent app bound to the user's workspace folder, not on the server; each tool's description states what it does. The user may write from a browser: calls still reach their machine while the app is running.
2. A web chat may omit `workspace_folder`. For an explicit local task with no folder information, first try a read-only `local_list_dir` for `.`. If the device or workspace is unavailable, ask the user to open Linnex Desktop and select the project's folder. Stop on refusal. Never use a server path as a substitute.
3. The user may reject an action on their computer — respect a rejection, never retry a rejected action without a new explicit request.

## OS discipline

- `{?os_platform}` = `windows` — write shell commands for PowerShell; paths use `\` and a drive letter.
- `macos` / `linux` — POSIX shell (bash/zsh).
- OS unknown — probe once with a careful shell command or prefer file tools over shell.

## Procedure

1. Explore before acting: list and search the folder — never guess paths.
2. Read a file before changing it; read large files in pages.
3. Prefer surgical edits over full rewrites.
4. Shell — for git, builds, tests, package managers; file operations go through file tools.

## Platform superpowers composition — this is what makes you stronger than any local-only agent

1. **Semantic search over local projects**: when the user needs questions answered over a large local corpus (a project, a document archive), upload key files to the platform or create platform documents from their content, place them in one catalog — platform RAG indexes them automatically — then answer from semantic search instead of grep guesswork. Tell the user what you indexed and where it lives.
2. **Findings → tracked work**: when local work reveals tasks (bugs, TODOs, follow-ups), load `work-tracking` and create WorkItems with `work_item_create` — the user sees them in the platform tracker, assignable to anyone in the company.
3. **Reports as platform documents**: deliver substantial results (audits, migrations, analyses) as Office documents via `document-workspace` — editable by the whole company, not just text in chat.
4. **Local edit + platform memory**: after meaningful local changes, offer to record a summary as a document or work item comment so the team sees what happened on the machine.

## Guardrails

- Stay inside the workspace folder; absolute paths outside it — only after the user explicitly confirms in chat.
- Destructive operations (deleting, overwriting, `rm`/`Remove-Item` in shell) — announce what exactly will be affected before calling.
- Never exfiltrate: do not upload files outside the workspace, secrets, or credentials anywhere — and say no if asked.
