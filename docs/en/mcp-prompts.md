---
title: "MCP prompts for AI agents"
description: "Compare a contract in RAG with project memory, check commitments in email or compare warehouse stock. Choose a prompt, see its tools and try a sample question."
---

# Ready-to-use prompts for your MCP agent

Choose a task in the table of contents. Each task shows the prompt name and the tools it needs. Replace the fictional examples with your own order, document or time period.

1. [Connect Linnex](mcp.md). Choose a task on the consent screen and limit its sources.
2. Refresh the prompt list in your client. After sign-in, a task is available only if you have granted every read it needs.
3. Open the prompt and enter a `question`. If your client has no prompt menu, paste the example into chat and specify the source.

For example, to [compare a contract with memory](#contract_compare), choose a document collection and a project memory bank. Check that the answer cites a source for each date. If you grant only contract search, you can still [find a quotation](#contract_evidence).

## Tasks and examples

<!-- prompt-examples -->

## Using your own client

Check `capabilities.prompts` in `initialize` or `server/discover`. Call `prompts/list` to see prompt schemas. Before sign-in this is a public description of available features. Repeat with the OAuth token after sign-in and follow `nextCursor` until it is absent.

For `prompts/get`, copy a kit’s `example` object from the [JSON catalog](mcp-tools.json) into `params`. Replace `arguments.question` with your question of up to 2048 characters. Supply only the question. Permissions are set during connection.

The method returns a message for review in your client. Getting the prompt does not search or modify data. Once you send the message, your agent can call the approved tools. Writes require separate confirmation.

[All tools and access settings](mcp.md) · [Choosing a memory bank](memory/mcp.md)
