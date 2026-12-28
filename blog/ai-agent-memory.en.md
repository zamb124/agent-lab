---
title: "How an AI agent knows a decision has changed"
summary: "The customer approved the budget, but an earlier note says there’s no funding. How {platformName} retrieves a decision, shows its source and lets you review conflicting notes."
date: 2026-02-13
updated: 2026-12-28
author: "{platformName} Team"
tags: [ai-agents, memory, networkle, flows, architecture]
cover: cover.png
---

You’re about to call TekhnoDar. A month ago, a colleague wrote “They’re not ready to discuss a budget yet” after a meeting. Yesterday an email came in confirming the amount. Which conversation will your agent remember when you ask it to draft a proposal?

Ideally, both. You need yesterday’s email for the figure. The old note explains why the first proposal left out prices. The agent needs to distinguish a customer decision from a colleague’s impression.

In {platformName}, the agent uses a memory bank in Networkle, the service that stores notes and links them together. We’ll use a sample deal to follow a message into the bank, see how the agent finds it and check what a teammate can correct.

## What goes into the meeting record?

The sales assistant in the screenshots uses a bank called `sales-assistant-memory`. It’s a Networkle workspace created from the `agent_memory` template. Here are the types of records you might find inside.

**Fact.** Dmitry asked for an estimate by Thursday. If the agent has already sent a quote for 24 locations, that’s a fact too. The system marks the agent’s own actions as `experience`.

**Observation.** Dmitry replies more quickly to emails with figures. Check how much evidence supports that observation. One email is a thin basis for a conclusion.

**Mental model.** Repeated observations can suggest a way to approach a customer. For example, bring a total cost of ownership estimate to the next meeting with TekhnoDar.

The links tell you how to read the records. Follow `supports` from an observation to its evidence and `supersedes` from an updated statement to the one it replaced. Other related records use `related_to`.

![The memory bank feed: mental models and observations are ordinary graph entities that can be opened and edited by hand](memory-feed.png "The sales assistant's memory bank in Networkle: every record is a card with a type, text, and relations")

Networkle already has records, duplicate detection and access controls. A sales rep can review and correct the agent’s interpretation in the same place they keep meeting notes.

## How a chat becomes a note

After a reply, the system collects the messages it hasn’t processed yet into a note called `LLM window <session_id>`. Each message retains its author’s role. The `memory_write` operation runs separately from generation. If it fails, the reply already sent stays in the chat.

What happens if the system retries the same write after a failure? Each stretch of conversation gets a key.

```python
digest = hashlib.sha256(
    f"{state.session_id}:{node_id}:{cursor}:{next_cursor}:{content}".encode()
).hexdigest()
```

Retrying the same window chunk does not create a second note — Networkle looks up the existing one by the `memory_retain_idempotency_key` attribute and returns it.

For each agent node, `llm_context_memory_cursor` tracks how far processing has reached. The next write includes only new messages. Once all nodes have passed a given point, earlier messages can leave the model’s context. The agent can look up the resulting records later.

Before processing the new note, the system searches for related records. It uses the first 2,000 characters, considers up to eight candidates and follows links one step out. These records reach the model as `known_entities` along with the user, company and purpose of the bank. This gives it a chance to spot that the budget email supersedes an earlier assessment.

![The relations tab of an observation: a Supersedes edge points to the replaced formulation, a Related edge to the budget fact](memory-entity-card.png "This is what consolidation looks like: the new observation is linked to its evidence fact and marks which old record it supersedes")

For the agent’s own actions the source is the execution log. Tool names come from `metadata.tool_calls`. The system collects `entity_id` and `entity_ids` from arguments and results, adds the first 400 characters of the reply and links the `experience` record to the affected entries.

## How the agent finds a record

Try the question in the screenshot below. “What matters to TekhnoDar when choosing a platform?” The memory lookup operation, `recall`, combines four ways of searching.

**By keyword.** PostgreSQL full-text search finds mentions of TekhnoDar and the platform. It ranks the matches with `ts_rank`.

**By meaning.** A note about a failed rollout might never mention the word “platform.” Semantic search can still find it. The system drops matches with a score below 0.1 to filter out weak results.

**By relationship.** Starting at the records already found, the search follows links one or two steps further. Here’s how each link contributes to the score.

```python
hop_weight = edge.confidence / (1.0 + max(edge.weight, 0.0)) / hop
```

Higher confidence increases the score. Each extra step reduces it. A budget entry can lead back to a note on how much the previous rollout cost the customer.

**By date.** Our question has no date. Ask “What did we agree last week?” and the search checks the event’s `occurred_start` and `occurred_end`. A Friday meeting can qualify even if the note was written on Monday, provided the meeting date was recorded correctly.

The search budget sets the breadth. `narrow` allows eight candidates and one hop, `standard` allows 16 and two, and `wide` allows 32 and two. Reciprocal Rank Fusion combines the lists. Each list contributes `1 / (60 + rank)` to a record’s score. A record found several ways gets credit for each match.

The system merges matches with the same type and normalized name. A model then reranks up to `width × 2` candidates. Superseded observations are filtered out.

![The recall debugger in the flow editor: records matched by the probe query, with their types and arrival channels](memory-recall-debugger.png "Probing 'What matters to TekhnoDar when choosing a platform?' before the agent runs: facts and observations with the record type and arrival channel")

Mental models come first when the system assembles context. The default allowance is 2,048 tokens. It covers the record name, content, quotes and 16 tokens of overhead per item. The debugger shows which sources the agent found for a particular question.

## What happens to the earlier assessment?

Back to the email. In our example, TekhnoDar has confirmed a budget of up to one million rubles. Delete the first note and it becomes hard to explain why the sales rep left out pricing. Leave both records unmarked and the agent may use the old one.

When the model spots a contradiction, it can connect the entries with `supersedes`. The earlier observation stays in the graph. The updated wording is what comes back in a normal memory lookup.

An earlier version of this article said people only review unresolved cases. We got that wrong. Every applied `supersedes` link creates a `memory_contradiction` card in the suggestions feed. The same pair of observations won’t create another card. A teammate can restore the earlier wording or revise both entries. Include that review time when estimating the cost of using memory.

![The memory graph: client clusters stitched together by generalizing mental models — 33 records and 54 relations](memory-graph-3d.png "Three client clusters connected by the model 'A pilot removes the fear of adoption' — memory that generalizes experience across deals")

## Which records are available in a chat?

Dmitry’s preferences for receiving quotes belong to his personal context. The system checks `subject_user_id` for these records. Shared information can go in the agent’s bank. The `scope_visible` filter checks `session_id` for records limited to a particular conversation.

Services pass access information in a signed message. OpenFGA checks permissions on records during retrieval. Before launch, try two test accounts and make sure a personal note from one never appears in answers to the other.

## Where to check what the agent recalled

[Connect a memory bank to your agent](/documentation/en/scenarios/flows/working-memory-bank/). It appears next to the model node on the canvas. Set `freshness_days` to limit how far back the agent looks. An agent can use multiple banks under different `memory.<slug>` names. Each model node takes one bank.

![The 'Sales Assistant' flow canvas: the memory resource next to the intake, search, and draft-reply nodes](memory-resource-canvas.png "Memory on the diagram is the same kind of resource as a model or a knowledge base; the entire configuration is in plain sight")

When the agent looks something up, open the memory indicator in chat. It shows how many records matched, the top three results and how long retrieval took. If a number in the reply surprises you, check those records first.

## Check memory from a different client over MCP

Start a fresh chat and [connect your agent via MCP](/documentation/en/mcp/). Choose the project recall preset and restrict access to one bank. Ask who suggested moving the delivery of order 417 and when it should ship. Ask for the note that supports the answer. Starting in a new chat tests whether the agent can find the decision without the previous conversation.

If the date in your task differs, choose **Recall decisions about a task** and provide the ID of the task assigned to you. The agent can compare the current deadline with the recorded decision. This preset cannot change deadlines.

## What does it cost to remember a conversation?

Suppose the agent translates a single email. If you never return to that exchange, extracting and storing facts can be an unnecessary expense. Processing a note uses a model, and the system also searches for related entries beforehand.

Processing takes time. A second chat may still miss the latest decision while the system works through the note. If the agent quotes an old figure, first check whether the new record is available and whether it names the right customer and date.

Try a few fictional orders. Change the date on one and leave another alone. Ask the same questions in fresh chats with and without memory. Time how long you spend explaining the terms again, checking sources and correcting mistakes. Compare model charges as well.

Start with one record. [Add a note](/documentation/en/scenarios/networkle/memory-first-note/) about a shipment being rescheduled. Then [search for it using different words](/documentation/en/scenarios/networkle/memory-recall/). If the agent gives you the right date, ask it to show where the change was confirmed.
