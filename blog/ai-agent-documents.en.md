---
title: "How to edit the same document as your AI agent"
summary: "You change the delivery date. An agent updates the price. See how Documents in {platformName} saves the edits, tracks versions and helps you check the original wording."
date: 2026-02-12
updated: 2026-12-28
author: "{platformName} Team"
tags: [ai-agents, documents, office, rag, collaboration]
cover: cover.png
---

You’re finishing a quote for a customer. Delivery has slipped by a week, so you change March 12 to March 19. Meanwhile, a colleague asks the agent to update the delivery fee.

You want to see both edits before you send the quote. The fee is easy to check against the price list. What happened to the date?

If the agent worked from yesterday’s attachment, you could get back a quote with the right fee and the wrong date. In {platformName} Documents, the first thing to check is which file everyone has open.

## Are you editing the same file?

Each document in a company folder has a `file_id`. The editor uses it to open the file, and the agent uses it to read or edit that file. Two quotes can have the same name and different IDs. If you and a colleague each received a copy, agree on which one to keep working on.

![An employee handbook, spreadsheet and presentation in one folder](documents-explorer.png "A folder can hold several file types. Each file has its own ID.")

When you open a file, `editor-config` picks an editor. Office documents and PDFs open in ONLYOFFICE. Diagrams and data tables have their own handlers. The interface calls `openFile` and the service selects the handler.

## Why an agent sometimes waits before editing

Say you’ve just typed “March 19.” You can see it on screen. The copy on the server might still say “March 12.” While the editor is open, it holds recent changes in a shared session.

Before editing, the agent asks ONLYOFFICE to save the current state via `forcesave` and waits for those changes to reach the file. That accounts for the pause. The agent can then work on the version that includes your edits.

![An employee handbook open in ONLYOFFICE](documents-editor.png "The person typing sees the change immediately. The agent needs to wait for the save.")

Now tell the agent exactly what to change. In a DOCX quote, it helps to give it the whole line.

> In the Delivery section, find “Local delivery — 500 ₽”. Change the fee on that line to 650 ₽. Leave everything else alone. If you find no matches or more than one, show me what you found without editing the file.

Check three things after the edit. Local delivery should cost 650 ₽, the fee in the other section should be unchanged and the delivery date should still read March 19.

The agent uses `documents_replace_text` for exact matches in DOCX, XLSX, TXT and CSV. If your price list is a spreadsheet and you know the cell, the agent can use `documents_update_cells`. Before making a bulk change, ask it to list every match.

## Who changed the price, and when?

`OfficeDocumentEvent` logs file creation, edits and saves. You can group those events by `file_id`. The service also keeps file revisions. `OfficeDocumentRevision.append` assigns the next revision number under a lock.

If the price changed overnight, start with the save time. Find the adjacent versions and compare them. The log can help you trace the change to a user action or an agent run. An anonymous visitor following a link may have no named company account.

## Who can open the quote?

The document inherits permissions from its folder. Before giving someone access to the entire Contracts folder, check what else it contains. You may only need to [share a single document](/documentation/en/scenarios/office/share-catalog-and-document/).

A public link at `/documents/p/{token}` can grant read access (`viewer`) or editing rights (`editor`). Anyone with an edit link can change the file without a company account. Revoke the link when the review is over.

The AI button in the editor uses the company account. The editor passes the company, user, workspace and file IDs in `platformAi`. Company settings determine model access and limits. An anonymous link alone doesn’t grant access to the model.

## What if you forget the file name?

A customer asks about returns. You remember a clause in one of the contracts. Open the relevant folder, [enable content search](/documentation/en/scenarios/office/catalog-rag-and-semantic-search/) and check which documents have finished processing.

A folder with `rag_index_enabled` has a search namespace called `office-catalog-{catalog_id}`. Its index points to the same `FileRecord` via `file_id`. Uploads, saves, moves and deletions trigger index updates. Search may still show the previous version while an update runs.

A scanned page without a text layer also needs optical character recognition. If search misses a return deadline, open the original page. A digit may have been misread or assigned to the next column of a table.

## Verify a quote from a folder over MCP

To check the wording of a contract, [connect your agent via MCP](/documentation/en/mcp/) and choose **Find evidence in a document folder**. Limit access to the contracts folder. Check whether indexing covers subfolders and how many files are ready. A title like “Contract 417” can identify a file. Confirming the terms requires a passage.

Ask for the return clause, file version and page. The agent can pass a reference to that same version to `documents_find` for verification. A search with no results while indexing is in progress leaves the question open.

## When prices live in a data table

A `DataTable` is a SQLite file in S3. Writes use a Redis lock. The interface and the agent’s tools share a list of permitted operations. A request can read data with `SELECT` or change rows in a user table. `ATTACH` and `PRAGMA` are unavailable. Column changes go through a separate API.

## Try it on a copy

Take a short quote with fictional details and [open it in the editor](/documentation/en/scenarios/office/edit-in-onlyoffice/). Change the date yourself and ask the agent to update one price. Close the file, reopen it and check both values.

You might finish changing one price while the agent is still reading the file. What if you need ten quotes ready by Monday? Make two identical sets of copies. Update one set yourself and ask the agent to update the other. Time each run until you’d be comfortable sending the quotes to customers. How much time went into checking and correcting the files? Look up the model charges before you decide how to handle the next batch.
