---
name: google-docs
description: Create, read, edit and share Google Docs through the configured Google Workspace connection.
allowed-tools: gdocs_append_text gdocs_create_document gdocs_delete_range gdocs_find_replace gdocs_insert_text gdocs_read_document gdocs_share_document
---

# Google Docs

1. Resolve the document ID from the supplied Google Docs link or creation result. For native Linnex documents use documents-platform.
2. Read before editing. Preserve unrelated content and use indices from the current document. Check the affected range after each replacement or insertion.
3. Share only at the user's explicit request. Confirm the recipient and minimum role first. Never enable public access implicitly. Return the link and describe verified changes.
