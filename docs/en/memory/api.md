---
title: "HTTP API"
description: "Create a NetWorkle bank, record events, check processing and retrieve evidence."
---

# Linnex Memory HTTP API

Select a bank in NetWorkle and open **Access and limits → HTTP API**. Choose **Copy cURL**. The command searches that bank only. For a publication, open the [catalog](/networkle/memory) and select **Test and connect → HTTP API**. The catalog uses the publication ID and revision shown on the card for the test search and both the MCP and HTTP examples. Omit `revision` from your request to read the latest available edition. The public page gives you a catalog request that does not use a search.

To repeat a search you have already run, open **Check → Run this search through MCP or API → Copy cURL** under its results. Set `PLATFORM_TOKEN` and run the copied command. It includes the exact time range and edition if you specified them. For a rolling time window, calculate new dates on each run. If you left the edition blank, a later request may see a newer release.

Switch between **Check**, **HTTP API** and **MCP** in the open card. After a successful search, **HTTP API** shows the command for your question. Switching tabs keeps the result and does not run another search.

Check the key owner’s company and permissions. The initial check and the subsequent API call use one search each.

Use a server token for a test company with the required bank permissions. The examples use a fictional order. Keep the token in a server environment variable.

[Open the read key form](/api-keys?create=memory) in the target company. The form suggests the name **Memory** and selects only `networkle:read` for the catalog, searches and task status. This permission also covers other NetWorkle data accessible to the key owner. Selecting a bank in a request does not restrict the key to that bank. Add `networkle:write` only for integrations that need to create banks or change data. Review access before [issuing the key](../scenarios/frontend/api-keys-create.md). Revoke it to disconnect the application.

```bash
export MEMORY_URL=https://linnex.io/networkle/api/v1
: "${PLATFORM_TOKEN:?Set PLATFORM_TOKEN first}"

memory_post() {
  curl --fail-with-body --silent --show-error \
    -H "Authorization: Bearer $PLATFORM_TOKEN" \
    -H 'Content-Type: application/json' \
    --data "$2" "$MEMORY_URL/$1"
}

memory_post memory/catalog '{}'
```

The `banks` list includes a `read_only` flag for each working bank. The `publications` list contains available releases. If either list is empty, check the company, identity and permissions. Skip to step 4 to search a release.

## 1. Create a bank and save an event

If you already created the bank in NetWorkle, use its name and skip `ensure`. Choose an unused name for a new bank.

```bash
memory_post namespaces/ensure '{"name":"sales_demo","template_id":"agent_memory"}'
memory_post memory/policy/get '{"namespace":"sales_demo"}'
```

Check `read_only` and stop if it is `true`. Use a stable event key such as an order ID and revision from your application.

```bash
memory_post memory/retain '{
  "namespace":"sales_demo",
  "content":"On March 6 the customer confirmed shipment 417 for March 19.",
  "idempotency_key":"order-417-rev-2"
}'
```

A `202 Accepted` response acknowledges intake. Save `note_id` and `task_id`. If the response is lost, retry with the same body and key. Check `created` and the note ID. Use a new key for a new decision.

## 2. Wait for processing

```bash
curl --fail-with-body -sS -H "Authorization: Bearer $PLATFORM_TOKEN" \
  "$MEMORY_URL/tasks/${TASK_ID:?Set TASK_ID from task_id}"
```

Poll `pending` or `running` tasks with backoff and a deadline. After `completed`, check the search results. For `failed`, `cancelled` or `rolled_back`, stop polling and inspect the task in NetWorkle. Analysis and search indexing can finish at different times.

## 3. Retrieve evidence

```bash
memory_post memory/recall '{
  "namespace":"sales_demo",
  "read_scope":"bank",
  "query":"When will order 417 ship?",
  "include_source":true,
  "budget":"standard",
  "max_tokens":1024
}'
```

Check `namespaces` and `items[].namespace`. Match each item’s `content` against available `source_note_id`, `source_excerpt`, `file_evidence` or `evidence_entity_ids`. The `score` is for ranking. Ask for clarification when `items` is empty or sources disagree.

| Option | Effect |
| --- | --- |
| `read_scope=bank` | Only the named bank. Set explicitly for isolated projects. |
| `bank_and_personal` | The bank and available personal memory. |
| `company` | Readable company spaces. Default for an unrestricted request. |
| `budget` | Search breadth — `narrow`, `standard`, `wide`. |
| `max_tokens` | Result budget, at least 128 tokens. |

## 4. Search a publication

Use a `publication_id` from the catalog. This example assumes `ru-law` is listed. Pin the returned `revision` to reproduce a search and pass `as_of` in `YYYY-MM-DD` format to filter by date.

```bash
memory_post memory/read '{"publication_id":"ru-law","query":"ежегодный оплачиваемый отпуск","max_tokens":750}'
```

<a id="limits"></a>

## Free allowance

Open **Access and limits** in NetWorkle. For company administrators, `memory/catalog` includes counters and the next renewal time `renews_at` under `allowance`. All banks use the same company allowance.

| Resource | Limit | Measurement |
| --- | --- | --- |
| Search | 1,000 per month | One successful bank or publication search, including empty results. Evidence retrieval for bank `reflect` counts as a search. |
| Write | 100 per month | Each started 8 KiB of UTF-8 text in a new record. A 9 KiB note uses two units. Replaying the same key and payload does not consume additional units. |
| Storage | 50 MiB | Record names, text and attributes in working banks. Deleting records frees space. |

Search and write limits reset on the first day of the month at 00:00 UTC. Stored content persists. Each limited operation stops without Memory charges. Check for `memory_search_limit`, `memory_write_limit` or `memory_storage_limit`. Reusing a key with a different payload results in a conflict. Use a fresh key for a new event.

## Management and errors

Use `POST /entities`, `POST /entities/query` and `GET`, `PUT`, `DELETE /entities/{entity_id}` for structured data. Manage edges through `/relationships`. Use the entity ID. Review dependencies and source notes before deletion. Use `POST /namespaces/reflect` for reasoning with citations and `POST /memory/import` to preview and confirm file excerpts.

Check token expiry for authentication errors, bank permissions for access denials and the request body for validation errors. Bound retries for transient failures. Keep credentials, note contents and excerpts out of logs.

[API reference](../api/index.md) · [MCP](mcp.md) · [Linnex Memory](index.md)
