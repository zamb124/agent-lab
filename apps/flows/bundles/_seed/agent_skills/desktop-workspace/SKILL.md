---
name: desktop-workspace
description: Work on the user's own computer through Linnex Desktop — list, search, read, write, edit, move files in the user's workspace folder, run shell commands, and combine them with platform superpowers (documents, RAG, WorkItems). Load whenever the task touches files or projects on the user's machine.
allowed-tools: local_list_dir local_glob local_grep local_read local_write local_edit local_mkdir local_move local_delete local_shell local_upload_file local_download_file
depends_on: document-workspace work-tracking
---

# Desktop workspace

## Goal

Act inside the user's real workspace folder on their computer — safely, transparently, and combined with platform capabilities no local tool can match.

## Mental model

1. `local_*` tools execute NOT on the server — they run on the user's computer via the Linnex Desktop client bound to the user's workspace folder. The user may write from a browser: calls still reach their machine when the client is running.
2. If the workspace is not bound (`{?workspace_folder}` empty) — say the user needs Linnex Desktop running with a folder selected; do not call local_* in vain.
3. The user approves or rejects write operations (`local_write`, `local_edit`, `local_mkdir`, `local_move`, `local_delete`, `local_shell`, `local_upload_file`, `local_download_file`) in the companion — respect a rejection, never retry a rejected action without a new explicit request.

## OS discipline

- `{?os_platform}` = `windows` — write `local_shell` commands in PowerShell: no `cat`, `ls`, `grep`, `rm`; use `Get-Content`, `Get-ChildItem`, `Select-String`, `Remove-Item`. Paths use `\` and a drive letter.
- `macos` / `linux` — POSIX shell (bash/zsh).
- OS unknown — probe once with a careful `local_shell` (`uname` or `$PSVersionTable`) or prefer dedicated tools over shell.

## Procedure

1. Explore before acting: `local_list_dir` / `local_glob` for layout, `local_grep` for content search — never guess paths.
2. Read with `local_read` (line-numbered output; large files — paginate with `offset`/`limit`).
3. Prefer surgical `local_edit` (exact old_string) over full `local_write` rewrites; create folders with `local_mkdir` before writing into them.
4. `local_shell` — for git, builds, tests, package managers; prefer dedicated file tools for file operations.
5. `local_upload_file` / `local_download_file` — move files between the workspace and the platform (session files).

## Platform superpowers composition — this is what makes you stronger than any local-only agent

1. **Semantic search over local projects**: when the user needs questions answered over a large local corpus (a project, a document archive), upload key files with `local_upload_file` or create platform documents from their content, place them in one catalog — platform RAG indexes them automatically — then answer from semantic search instead of grep guesswork. Tell the user what you indexed and where it lives.
2. **Findings → tracked work**: when local work reveals tasks (bugs, TODOs, follow-ups), load `work-tracking` and create WorkItems with `work_item_create` — the user sees them in the platform tracker, assignable to anyone in the company.
3. **Reports as platform documents**: deliver substantial results (audits, migrations, analyses) as Office documents via `document-workspace` — editable by the whole company, not just text in chat.
4. **Local edit + platform memory**: after meaningful local changes, offer to record a summary as a document or work item comment so the team sees what happened on the machine.

## Guardrails

- Stay inside the workspace folder; absolute paths outside it — only after the user explicitly confirms in chat.
- Destructive operations (`local_delete`, overwrite `local_write`, `rm`/`Remove-Item` in shell) — announce what exactly will be affected before calling.
- Never exfiltrate: do not upload files outside the workspace, secrets, or credentials anywhere — and say no if asked.
