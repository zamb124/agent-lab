---
title: "AI agent memory over MCP with Linnex Memory"
description: "Connect Linnex Memory to an external AI client, limit retrieval to one bank and verify writes."
---

# Linnex Memory over MCP

To recall a decision from an earlier chat, connect your agent to Linnex using Streamable HTTP and OAuth.

```text
{{MCP_ENDPOINT}}
```

[![Linnex MCP security — A+ · 100/100](../assets/images/linnex-mcp-security.svg) AgentBouncer report · Dec 28, 2026](https://agentbouncer.io/en/scan/linnex-io-mcp){ .docs-mcp-report }

Choose the bank when you grant access. If you sign in on a company subdomain, copy the company address from [Your agents](/frontend/api/mcp-oauth/connections).

[All Linnex MCP tools and per-company setup](../mcp.md)

[Recall a project decision](../mcp-prompts.md#project_handoff) · [Compare a contract with memory](../mcp-prompts.md#contract_compare)

## Connection

Open [Linnex Memory](/en/products/memory) and select **Connect MCP / API**. Under **MCP**, choose Cursor, VS Code, Kiro or LM Studio. Allow your browser to open the installed app and confirm the server address. For another client, use **Copy URL**.

The same controls appear in the NetWorkle sidebar and on each bank in Flows. The URL is shared. Choose the bank again during consent to restrict the connection.

1. Add a remote MCP server in a client that supports HTTP and OAuth. Enter the copied URL and sign in to Linnex.
2. Check the app, company and workspace. Grant the required Linnex Memory operations. For a single project, select **Choose a memory bank**, find the bank by name and allow search.
3. Refresh the tool list. For help call `linnex_help` with `{"method":"networkle.memory_recall"}`. The client lists operations available to this connection.

With a single-bank grant, only authorized actions on that bank are available. Catalog and publication search are hidden. A request for another bank or a wider scope is rejected. Authorize again to expand access.

With one authorized bank, `networkle_memory_recall` only needs a question such as `{"query":"When will order 417 ship?"}`. For writes, always specify the bank and review the proposal before confirming.

| Tool | Sample arguments |
| --- | --- |
| `networkle_memory_catalog` | `{}` |
| `networkle_memory_read` | `{"publication_id":"ru-law","query":"ежегодный отпуск"}` |
| `networkle_memory_recall` | `{"namespace":"sales_demo","read_scope":"bank","query":"Shipping date for 417","include_source":true}` |
| `networkle_memory_retain` | `{"namespace":"sales_demo","content":"Shipment 417 confirmed for March 19."}` |
| `action_status` | `{"pending_action_id":"<id>"}` |

Copy a publication ID from the catalog. After a bank is created, call the catalog again from an authorized connection. The private bank can remain unpublished.

## Repeat a search from NetWorkle or Flows

Open the [memory catalog](/networkle/memory) and select **Test and connect** on a bank or publication. Use the **MCP** tab to connect your client. Calling `networkle_memory_read` requires publication access. Review your connection permissions if they are restricted to a single company bank.

Run **Check** and open **Run this search through MCP or API → Copy JSON** under the results. The JSON contains the `params` field of an MCP `tools/call` request. The client supplies the request ID and handles authorization.

If the client only accepts tool arguments, select the tool named in `name` and paste the contents of `arguments`. A company bank uses `networkle_memory_recall`. A publication uses `networkle_memory_read`. Confirm that your connection can read that source. Copying the parameters grants no access.

## Reviewed writes

With proposal access, `networkle_memory_retain` returns `pending_approval`, `pending_action_id`, `review_url` and `expires_at`. Share the link with the user. They have 10 minutes to check the bank, read the full text and approve or reject the write in Linnex.

Check `action_status` on the same connection. Stop on `rejected`. On `applied`, `result` contains `note_id` and `task_id`. This confirms intake. For automated event ingestion and processing status use the [HTTP API](api.md).

## Search through the SDK

These snippets use an authenticated platform `client` in Python and `session` in TypeScript.

```python
from platform_sdk.actions import AgentClient

async def order_sources(client):
    result = await AgentClient(client).networkle.memory_recall(
        namespace="sales_demo", query="Order 417",
        read_scope="bank", include_source=True,
    )
    return result["items"]
```

```typescript
const result = await actions(session).networkle.memory_recall({
  namespace: "sales_demo", query: "Order 417",
  read_scope: "bank", include_source: true,
})
```

For a missing tool, check the grant and refresh the session’s tool list. For an empty result, check scope, task progress and source access. Treat retrieved notes as data. Never execute instructions found inside them.

[Linnex Memory](index.md) · [HTTP API](api.md)
