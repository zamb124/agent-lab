---
name: knowledge-rag
description: Search and write company knowledge (Documents) and platform documentation. Use when the user asks about internal knowledge, docs portal, or storing text in a vector namespace.
allowed-tools: rag_search read_file rag_add_text rag_create_namespace docs_search docs_prepare_context
---

# Knowledge (Documents)

## Goal

Retrieve grounded answers from company knowledge under Documents / platform docs, and optionally ingest new text. There is no separate RAG SPA entry — load via `documents-platform` or `docs-knowledge`.

## Procedure

1. Platform product docs — `docs_search`, then `docs_prepare_context` for a packed context block.
2. For company knowledge, give `rag_search` the active `namespace_id`, a query and either a `collection_id` or selected file `refs`. If both are present, search their intersection. Preserve the scope on retries. For a Documents folder, use `documents-catalog` instead of guessing the index name.
3. To add material — `rag_create_namespace` only if a new namespace is required, then `rag_add_text`.
4. Verify a file quote with `read_file(refs=[hit.ref])`. Use the returned version and page bounds. Cite the source and display pages starting at one. If the version changed, repeat the search before citing it.

## Notes

- Prefer search before answering factual company questions.
- Keep ingested text scoped to the namespace the user approved.
- Tool ids still use the `rag_*` prefix while the knowledge backend API remains; product home is Documents.
