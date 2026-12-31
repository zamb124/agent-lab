---
title: "Linnex MCP for AI agents"
description: "Connect your agent to project memory, cite documents with RAG and draft a reply in Sync using a Wiki policy. Configure OAuth and company permissions."
---

# Connect your agent to Linnex

Open the MCP settings in the app where you use your agent. Add a remote server and paste the address below. Your app needs to support **Streamable HTTP** and **OAuth**.

```text
{{MCP_ENDPOINT}}
```

[![Linnex MCP security — A+ · 100/100](assets/images/linnex-mcp-security.svg) AgentBouncer report · Dec 28, 2026](https://agentbouncer.io/en/scan/linnex-io-mcp){ .docs-mcp-report }

AgentBouncer checked the public server at this address. You decide which documents the agent can read. Review the permissions before you grant access.

If you work on a company subdomain, copy the address from [Your agents](/frontend/api/mcp-oauth/connections). Use `https://{subdomain}.linnex.io{{MCP_PATH}}` with an active company subdomain. An unknown subdomain returns 404. Each address requires its own login. Remove the old Linnex registration when switching addresses.

1. Choose your client under [connections](/frontend/api/mcp-oauth/connections). Use the installation link for Cursor, VS Code, Kiro or LM Studio, or copy a terminal command.
2. Start sign-in in your client. Check the publisher, company and actions. You can restrict access to a page, a bank or a collection. Keep credentials out of chat.
3. Refresh the list of tools. Reconnect if the client still shows the old list. Ask the agent to check permissions with `linnex_help`.

Use the provided installer or command for Cursor and OpenCode. The `?connect=1` parameter requests immediate sign-in. If your client remembers the public list and never offers to sign in, append this parameter to the server URL.

[Ready-to-use prompts and required permissions](mcp-prompts.md)

## Try a first task

### Resume a project in a new chat

> When are we now shipping order 417? Find the latest agreement and cite the source.

Open the restrictions on the consent screen and select **Choose a memory bank**. Find your project bank by name and check the permission summary before you approve. Start a new chat, ask for the decision and compare the answer with the note in [Linnex Memory](memory/mcp.md). When access is limited to one bank, `networkle_memory_recall` can use just the question. Linnex supplies the bank and restricts search to it. Published reference material requires separate permission. Proposals to save data still require an explicit destination and approval.

### Find a shipping deadline in a contract

> Find the shipping clause. Quote a short passage with the section and page. Tell me if the documents do not give a deadline.

[Index the documents](/documentation/en/scenarios/office/catalog-rag-and-semantic-search/) first. Under RAG, select **Choose a workspace** and enter the collection ID from the source settings. If you choose a different workspace from the list, enter the collection again. After sign-in, `rag_search` uses the approved workspace and collection. The agent can omit both IDs. A conflicting ID is rejected.

```json
{"query":"When is the shipment due?","limit":5}
```

Search returns up to ten passages per request. Page numbers and file versions are included when available. `page_index` starts at zero. Source permissions apply. Queries may count against the company's usage limits.

To verify a quote, repeat `rag_search` in the same workspace and collection. Pass one to ten `ref` objects from the results in `refs`. Each needs `file_id`, `checksum`, `page_start` and `page_end`. Both page bounds are zero-based and inclusive. If the version changes or the source lacks a checksum or page bounds, get a fresh result before citing it.

### Compare a contract with project memory

> What date does the contract specify and when did the team agree to ship? Show both sources.

Choose **Compare a contract with project memory**. Specify a memory bank in the restrictions and enter a RAG collection. If the contract says March 12 and a note says March 19, show both dates. A note alone cannot amend the contract.

### Check meeting times from an email

> Check the two proposed times in this thread against my Sync meetings. Show overlaps and draft a reply.

Provide the mailbox, folder and UID of the original email. Check the time zone. The calendar shows visible Sync meetings only. Other calendars and personal commitments may be missing. This selection grants read access only.

### Compare the agreement with the discussion

> Check the linked Wiki policy and draft a reply to this Sync thread. Hold the message for review.

Provide the page and thread links in the client. To send a reply, allow the proposal and check the text and recipient in Linnex.

### Find evidence in a document folder

> What return conditions are in the Supply folder? Cite the file and version.

Choose **Find evidence in a document folder**. Click **Choose a document folder**. Search by name or ID. For folders with matching names, check their parent paths and confirm the selected ID. The semantic search badge describes the setting. Check indexing progress separately. Search includes nested folders if the index covers them. Browsing available folders and titles with `documents_list_catalog` requires separate permission.

1. Use `documents_catalog_rag_status` to check index coverage. Flag any files still pending.
2. Pass `catalog_id` and `query` to `documents_find`. Use `lexical` for titles or `semantic` for meaning. The default chooses automatically. A file name alone cannot establish the contract terms.
3. To verify a passage again, pass its returned `ref` with checksum and page range in `refs`. Report missing evidence if the version or passage is unavailable.

### Pick a task and grant only the access it needs

- **Compare a file with project memory**. Choose a folder and a memory bank. Ask for the due date in the file and the latest team decision.
- **Check a Wiki policy against a contract**. Select the Wiki page and RAG collection. Ask for quotes from both and flag any disagreement.
- **Review the inbox without marking mail as read**. Choose a mailbox and ask which messages need an answer today.
- **Compare email commitments with my tasks**. Match a conversation to your open tasks by order number. Check uncertain matches yourself.
- **Summarize channel conversations**. Choose a Sync channel and date range. Ask for decisions and open questions, with links to the discussion.
- **Check stock across warehouses**. Provide a product ID. Compare on-hand and reserved quantities in the same units.

### Plan tasks and meetings

> Which tasks are due by Friday? Compare their deadlines with my Sync meetings.

Choose **Plan tasks and meetings** to list open tasks assigned directly to you in this workspace, read one of your tasks and check scheduled Sync meetings. Provide dates and a time zone. Once someone else is assigned, even the task ID no longer gives access.

Choose **Recall decisions about a task** to compare one task with project memory. Restrict access to the task ID and a single bank. Ask for the due date and the recorded decision separately. This preset only reads data.

### Save a verified passage to memory

1. Grant `documents_find` for one catalog and separately grant `networkle_memory_import` for one bank. Find a semantic match and repeat the query with only its `ref` in the `refs` array.
2. Check the quote, file version and page. For a unique verbatim match on a single page, `quote_range` has the zero-based `start` and exclusive `end`. Never guess missing offsets.
3. Pass one entry with `ref`, `start`, `end` and a brief `subject` in `selections`. Review the quote and target bank at the approval link. Saving requires approval.
4. After a successful status, locate the object with `networkle_search_entities` and recall the fact with `networkle_memory_recall`. For a published snapshot, use `networkle_memory_catalog` and `networkle_memory_read` and select the revision you need.

### Compare listings and inventory

Select the availability preset and restrict it to a store and a warehouse. Ask “Can I order the 500 ml flask and how many units are free?” Pass the `product_id` from `shop_offers` to `stock_availability`. Check the storefront flag and the stock by location separately. The free quantity in `available_quantity` already excludes reservations. This check creates no reservation.

### Estimate a pickup route

Check pickup with `shop_store`. Provide the departure and pickup addresses. Resolve ambiguous results from `geo_suggest` before using `geo_route` to get metres and seconds. The estimate excludes live traffic and does not check delivery coverage.

### Connect company assistants

1. Open **Company tools** and choose up to 12 template assistants you can edit in Flows or try through a group. Verify the company, names and trial permission.
2. Refresh the list in a client that reads names from `tools/list`. Each selected assistant appears under its own name with a tool ID like `company_agent_…`.
3. Pass only `message`. Open the proposal link and check the text and usage limit. After approval, the assistant runs without company tools or memory. Use `action_status` for its answer.

Changing one assistant's version requires new consent for that assistant. Other selected versions remain available. This connection does not publish custom code or linked third-party servers.

### Share an assistant with a group

Company administrators with edit and share access in Flows can open [Your agents](/frontend/api/mcp-oauth/connections) → **Assistants for company groups**. Select a version and a group, review the audience and confirm. Members need view access and can read the role instructions during approval.

Choose **Editors only** and confirm to unpublish. A group change, deletion, new version or rollback invalidates the previous publication. Members must reconnect even if the same group regains access.

## Tools and permissions

Before sign-in, clients can inspect read schemas. After sign-in, only granted actions are visible. Changes and assistant test runs require approval. Search granted actions with `linnex_help` and check a proposal with `action_status`.

[Download read schemas and permission presets as JSON](mcp-tools.json)

<!-- mcp-catalog -->

## Test and revoke access

`initialize` and `tools/list` return JSON-RPC responses. If a tool call returns 401, start OAuth sign-in. For permission errors, check the company address, source access and collection. Reconnect after changing permissions.

If your client cannot list tools, check [the public Linnex server on Glama](https://glama.ai/mcp/connectors/io.linnex/linnex) for the latest connection test and tool list. For a company workspace, check its server address and your permissions separately.

In [Your agents](/frontend/api/mcp-oauth/connections), select the client and revoke access. Verify revocation by repeating a previously allowed read. Public schemas can remain visible.

Clients that support the experimental Server Cards extension can discover the server via the [AI Catalog]({{AI_CATALOG}}) and read the [MCP Server Card]({{SERVER_CARD}}). For a company, use both paths on its subdomain. The card lists the server address and protocol versions. Data access requires sign-in.

[Linnex plugins and skills]({{MCP_PLUGINS}}) · MCP Registry {{MCP_REGISTRY}}
