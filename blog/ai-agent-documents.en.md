---
title: "A Document Edited by Both Human and Agent"
summary: "How Documents works in {platformName}: one file_id instead of attachments, agent edits serialized through forcesave of the live editor, catalog-wide RAG indexing across all file types, and an audit journal that shows who changed what. A look at the mechanics with screenshots from a live deployment."
date: 2026-02-12
updated: 2026-12-27
author: "{platformName} Team"
tags: [ai-agents, documents, office, rag, collaboration]
cover: cover.png
---

The debate about whether models can write text is over — they can. The real question is different: can an agent work in the same document as a human without clobbering the other person's edits, while seeing the current version and answering for its own changes? This article takes apart how Documents works in {platformName}: how a file stops being an attachment, how an agent edits docx and xlsx while a human has the editor open, how file contents reach the agent's search, and why the AI button inside the editor knows which document you're editing. Every screenshot is a live deployment; all the mechanics are from the code.

## Why "generate a file and send it back" doesn't work

The standard model of AI assistants with documents is the attachment: you upload a file into a chat, the model does something with it, and sends back a new file. It falls apart on the second iteration. Versions multiply: "contract.docx", "contract_v2.docx", "contract_final_final.docx" — and none of them is the truth. After sending the file, the agent goes blind: it doesn't know what you fixed by hand, and its next edit overwrites yours. Human and agent aren't working in a document — they're corresponding with attached copies.

A document in {platformName} is built differently: a file with a single public `file_id`, living in a catalog of the company workspace. Not a copy in a chat, not a task attachment — one instance that everyone references: the human in the editor, the agent in its tools, the link in an email. Let's look at what follows from that.

## One file, many faces

The first engineering decision you meet at the door: files have different natures. A text contract, a spreadsheet of segment analysis, a presentation, a PDF, an image, a visual diagram — each has its own renderer and its own operations. Instead of a zoo of special cases, there's a single handler registry: the `editor-config` endpoint accepts any `file_id` and answers which handler should open it — OnlyOffice for office formats and PDF, viz for diagrams, data_table for data tables, native viewers for media and text. The UI just calls `openFile` — the modal becomes whatever editor is needed.

![The Documents explorer: workspace catalogs, files of different types — docx, xlsx, pptx — in one tree](documents-explorer.png "The Documents catalog: the handbook, segment analytics and a presentation sit side by side — all sharing one access mechanism")

The same uniformity works for the agent: it doesn't have separate "word tools" and "excel tools" at the mechanics level — it has operations on documents, and the service hides the format differences.

## The agent edits while you're working in it

The agent's document toolkit isn't limited to "read this file". It's about two dozen operations: open a document into execution state, search catalogs, read, replace text, append text, update spreadsheet cells, create, rename, move, manage access and public links.

Two names deserve a closer look. `documents_replace_text` supports `.docx`, `.xlsx`, `.txt`, `.csv` — text replacement happens inside binary office formats, not just plain text. `documents_update_cells` edits spreadsheet cells. This is no longer "summarize the document" — it's editing: the agent can change the price in a specific row of a commercial proposal.

But the key engineering detail hides in one line of the tool's documentation: before mutating, the service synchronizes the open OnlyOffice editor through forcesave. Here's why. Collaborative editing in OnlyOffice keeps the live document state in the editor session; it's flushed to disk by callback — not instantly. If the agent overwrote the file "from outside" while a human is finishing a paragraph, someone's work would vanish. So before any mutation, the agent waits for the live state to flush into the file, and only then edits. The version conflict isn't resolved — it never happens.

![A document open in the editor: the live OnlyOffice state — exactly what forcesave flushes to disk before the agent's edit](documents-editor.png "The employee handbook in the editor: while a human writes, the agent won't overwrite the file on top — synchronization comes first")

The reverse direction works symmetrically: saving from the editor writes an event to the file journal and refreshes the index — the agent sees the human's fresh version, not the one from an hour ago.

## The AI button inside the editor knows your document

The editor itself has built-in AI — but it's not a foreign stack and not "bring your own OpenAI key". The `aiSettings` point at the platform's own LLM endpoint, and authorization runs on the editor JWT with a `platformAi` claim carrying `company_id`, `user_id`, `namespace` and — crucially — `file_id`. The model answering in the document's side panel knows which file you're sitting in, in which workspace, with which rights. A public anonymous link gets no AI — access to the model is a company capability, not a property of the text.

This is a fundamentally different construction from an external AI plugin: the request doesn't leave for a third-party stack with someone else's keys, billing and limits are the shared platform ones, and document context passes honestly instead of through user copy-paste.

## Document contents reach the agent through search

Editing is half the story. The other half is reading. It's not enough for the agent to open a specific file by link: it needs to answer "what do our documents say about return conditions?" without knowing in advance which file contains the answer.

That's what the catalog flag `rag_index_enabled` is for. An enabled catalog gets a RAG namespace `office-catalog-{catalog_id}`, and files are indexed by their existing `file_id` — without copying bytes; the index references the same `FileRecord`. Office text isn't the only thing indexed: the category list includes PDF, presentations, images, audio, video, emails, ebooks — the ingestion pipeline extracts content from all of them.

The key word is incremental. Hooks sit on upload, save, delete, move, copy, restore: save a document in the editor — the index refreshes; delete one — it disappears from search; move to another catalog — the index entry travels with the file. There's no nightly reindexing "on schedule" during which the agent answers from yesterday's versions.

## A journal that shows every author

Collaboration without accountability is chaos with good UX. So every file has an event journal, `OfficeDocumentEvent`: an append-only feed keyed by `file_id` recording actions — creation, edits, saves. Alongside it live revisions: `OfficeDocumentRevision.append` issues the next version number under a lock, the first being number one.

The practical meaning is simple: when the morning version of the contract differs from the evening one, the question "who did this" has an answer — human or agent, which execution turn, at what time. An agent whose edits are invisible isn't a colleague — it's a poltergeist.

## Access and anonymous links

Inside the company, access runs through OpenFGA, and a document inherits its catalog's permissions: grant a person or a group access to the "Contracts" catalog and the nested files come along — no per-file grants needed. The agent works inside the same permission perimeter: its tools are the same APIs, the same access checks, no "service" bypasses.

Externally, a document is released through a public link of the form `/documents/p/{token}` with `viewer` or `editor` permission. An editor link is anonymous collaborative editing: an external lawyer edits the contract with no account in your company, and you see their edits in the same journal. The token can be rotated or revoked; it doesn't substitute session access.

## Data tables — same SQL for human and agent

A special case of a document is the DataTable: a SQLite file in S3 under a Redis mutation lock. Both the human in the UI and the agent in tools go through one whitelist: a single SELECT or DML against user tables, `ATTACH` and `PRAGMA` forbidden, column DDL only through the typed API. When the agent writes "update the status in row 42", it executes the same dialect the interface shows you — not a private SQL with extended rights.

## Verify a quote from a folder over MCP

To check the wording of a contract, [connect your agent via MCP](/documentation/en/mcp/) and choose **Find evidence in a document folder**. Limit access to the contracts folder. Check whether indexing covers subfolders and how many files are ready. A title like “Contract 417” can identify a file. Confirming the terms requires a passage.

Ask for the return clause, file version and page. The agent can pass a reference to that same version to `documents_find` for verification. A search with no results while indexing is in progress leaves the question open.

## The honest cost

Now for what this costs and where it breaks.

Indexing quality is bounded by extraction quality. A scanned PDF without a text layer means OCR; a table with multi-level headers reads worse than flat text, and the agent answers exactly as well as the content could be extracted. Text replacement in docx works by string match: "change the wording in the second paragraph of section three" means first reading and understanding the structure, and only then a replace with an exact `find`.

Forcesave before mutation costs time: the agent's edit waits for the editor flush, and on an actively edited file that's a noticeable pause. We consider that price fair — a pause beats a lost paragraph.

And finally: the journal with revisions grows without bound along with the file. On long-lived documents with active agents that's hundreds of events — storage is cheap, but the feed needs truncation when served, which is easy to forget.

The next step is yours: open Documents in the demo, enable the RAG index on a catalog, and ask the agent about content that lives inside files. Then try to break it: open a document yourself and ask the agent to change text right under your cursor. What happened — and what did you expect? We're genuinely curious.
