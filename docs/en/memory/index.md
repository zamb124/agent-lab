---
title: "Linnex Memory"
description: "Connect long-term memory to AI agents, verify answers and separate project data."
---

# Memory for AI agents and applications

A customer moves shipment 417 from March 12 to March 19. A sales rep records the change in NetWorkle. When a colleague asks about delivery in a new chat, the agent can retrieve the order number, revised date and supporting evidence.

Use the same company and bank name (`namespace`) across NetWorkle, Flows and your application. Each caller needs permission to access the bank.

The **Create memory bank** action creates a shared company workspace. By default, company members can read and edit its records. Check the audience before adding data. Use a fictional order for your first test.

## Choose a source

| Goal | First step |
| --- | --- |
| Share team decisions | [Create a memory bank in NetWorkle](/networkle/namespaces?create=memory), enter a unique name and [add a note](../scenarios/networkle/memory-first-note.md). |
| Keep context between conversations | [Connect a working bank in Flows](../scenarios/flows/working-memory-bank.md). |
| Use a reference collection | [Connect a release in Flows](../scenarios/flows/connect-memory-bank.md) or select a publication from the API catalog. |
| Save events from another system | [Create a bank and use the HTTP API](api.md). |
| Search from an external AI client | [Configure MCP and limit access](mcp.md). |

## Try a search without creating a bank

1. Open the [memory catalog](/networkle/memory) and sign in to the right company. **Browse banks** on the product page opens the same catalog.
2. Select **Public**. If the “Трудовое право РФ” reference is available, filter by “заработок” (earnings). Filtering descriptions does not use your search allowance.
3. Choose **Test and connect**, enter “средний заработок” (average earnings) and select **Check**. This uses one search.
4. Check the edition and open the original source. Expand **Run this search through MCP or API** to use it in an integration. To give an agent ongoing access, [attach the publication in Flows](../scenarios/flows/connect-memory-bank.md).

If nothing appears, clear the filters and check the active company. The catalog shows available company banks and current publications. You can test a search before creating an agent.

## Search your own bank

Select **Check** after creating a bank. To return later, select the bank in NetWorkle and open **Access and limits → Check**.

Enter “order 417” and press Enter. Review the records an agent would receive, including quotes and links when available. This search does not generate a model answer. If no results appear, check the bank selection and whether your note has finished processing.

Open **Run this search through MCP or API** under the results. Copy the [cURL command](api.md) for your terminal or the [tool parameters](mcp.md) for your MCP client. Both include your question and search settings. Check the text before sharing it. Copying uses no searches.

Each completed request, even one with no matches, uses one search from the active company’s allowance. When the allowance runs out, the next request stops without a charge.

## Verify the answer

1. Save “On March 6 the customer confirmed shipment 417 for March 19” in a test bank. Wait for analysis.
2. Start a new chat and ask “When will order 417 ship?” Check the [search result in NetWorkle](../scenarios/networkle/memory-recall.md).
3. Open the source. Check the order number, decision date and shipment date. If two dates conflict, ask for both sources.
4. Ask about a different order. Without evidence, the agent should ask for an order number or confirmation.

## Separate data

**Working banks** store records for authorized people and applications. Assign access separately for each project. A bank name identifies the destination. Set `read_scope=bank` to search just that bank.

**Publications** provide released reference content. Save `publication_id` and `revision` with your answer so you can verify the exact release later. The catalog depends on the company and available releases.

**Sources** help people check an answer. Store excerpts only where readers have permission to see the source. Check the audience before sharing a result in another chat.
