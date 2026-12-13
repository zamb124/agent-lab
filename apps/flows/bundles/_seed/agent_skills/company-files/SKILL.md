---
name: company-files
description: Locate, search and update platform files and attachments by file ID.
allowed-tools: delete_file edit_file glob_files grep_files list_files replace_file
depends_on: document-workspace
---

# Company Files

1. Use list_files, glob_files or grep_files to identify the file in company storage. Resolve ambiguous names before making changes. Local paths belong to desktop-workspace.
2. Load document-workspace to read or create a file. For a precise edit, read the latest version and change only the requested part. Preserve the original when a new copy is requested.
3. Confirm destructive changes with the user before acting. Check the result by file ID and return it for opening in the chat.
