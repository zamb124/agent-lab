---
title: "How we store, read, and fix agent memory in {platformName}"
summary: "An engineering walkthrough of agent memory in {platformName}: a graph of typed records in Networkle, consolidation through the note-processing pipeline, hybrid recall over four channels, and supersession without deletion. Real numbers and formulas from the code, screenshots from a live stack."
date: 2026-02-13
updated: 2026-12-27
author: "{platformName} Team"
tags: [ai-agents, memory, networkle, flows, architecture]
cover: cover.png
---

When an agent has been negotiating with a client for two weeks, the dialogue no longer fits the context window. Even when it formally does, the model's attention to the middle of long contexts degrades, and a fact the client mentioned ten days ago physically goes unnoticed.

There are effectively three memory designs on the market, and all three share one root. The conversation window overflows and grows linearly in cost. A vector archive turns within a month into a dump of paraphrased copies, where the outdated is indistinguishable from the current and a record cannot be corrected — only appended with yet another copy. Model-generated summaries lose not facts but sources: a month later there is no way to reconstruct where "the client is not ready for a budget" came from, an email or the model's imagination during yet another recompression. Everywhere records are untyped, unlinked, and owned by no one in particular, so we started from the data model rather than the retrieval method.

In {platformName} we keep agent memory as a graph of typed records in Networkle — our graph-based service for storing entities and information. Writing goes through the same processing pipeline that handles managers' notes. Reading is hybrid search, and mistakes are corrected by supersession in which the old version never disappears. Everything below is at the level of constants and formulas from the code, including the places where the system breaks — and there are plenty of those.

## Records and edges

An agent memory bank is an ordinary space in Networkle created from the `agent_memory` template. In the examples below it is called `sales-assistant-memory`, the memory of a sales assistant.

There are three record types. A fact is a statement about the world: "at TekhnoDar decisions are made collectively", "Dmitry Kozlov asks for materials before Thursday". Facts have an `experience` subtype — records of the agent's own actions: "sent Dmitry the calculation for 24 stores". The difference matters: facts about the world are learned from outside, while experience is the agent's biography, and it is assembled through a different path, more on that below. An observation is a working hypothesis with a note about the basis of confidence: "TekhnoDar responds faster to emails with numbers, verified three times". An observation can be refuted, a fact cannot, and the pipeline distinguishes between them during extraction. A mental model is a crystallized answer to a recurring question: "how to sell to TekhnoDar — with numbers and cost of ownership". When memory is read, models always go to the top of the response.

Records are connected by typed edges: `supports` leads from an observation to its evidence fact, `supersedes` from a new formulation to the one it replaces, `related_to` links associatively. An edge carries weight and confidence, and both participate in read-time scoring — we will show the exact formula shortly.

![The memory bank feed: mental models and observations are ordinary graph entities that can be opened and edited by hand](memory-feed.png "The sales assistant's memory bank in Networkle: every record is a card with a type, text, and relations")

The store could have been a separate one, and that was the obvious path. But Networkle already hosts note processing, deduplication, OpenFGA permissions, and the card and graph UI. Memory placed there gets all of this without a single line of code, and a human looks at it with the same eyes they use for managers' working notes. A separate store would have meant a second, stripped-down copy of the entire contour plus an integration someone would have to maintain.

## How a turn closes into a note

The write path begins after the agent's turn completes, outside the LLM loop. The runtime renders the closed prefix of the context window into "role: text" pairs and sends it to the bank as a short note titled `LLM window <session_id>`. Writing runs as a durable `memory_write` activity in the workflow ledger: if retain fails, the turn that already answered is not rolled back, and when execution restarts the activity replays from the journal without writing again.

Idempotency here rests on a deterministically assembled key:

```python
digest = hashlib.sha256(
    f"{state.session_id}:{node_id}:{cursor}:{next_cursor}:{content}".encode()
).hexdigest()
```

Retrying the same window chunk does not create a second note — Networkle looks up the existing one by the `memory_retain_idempotency_key` attribute and returns it.

The second detail is the cursor. The execution state (`llm_context_memory_cursor`) keeps a per-node mark `agent-memory:{node_id}` recording which part of the window has already been written, and the next turn writes only the delta. But the important part is that the cursor works in the opposite direction too. The runtime periodically drops the window prefix that every cursor has passed: it takes the minimum across them, and messages before that mark leave the model's context. So in our design memory carries the load of context compression: what has been written to the bank no longer has to sit in the tokens of every turn — when needed, it comes back through recall.

The note then enters the same processing pipeline that handles managers' notes: the same extraction LLM, the same entity-type and relationship-type prompts. There is one difference, and it is the decisive one. In a memory bank the pipeline reads memory itself before analyzing: the new note's text (the first 2000 characters) goes into recall as a query with a narrow budget, 8 candidates and a graph depth of 1 hop. The facts and observations found are injected into the extraction prompt as `known_entities` — "here is what you already know" — together with the entities of the user and the company. The bank's mission, a formulation of what this memory is for, goes into the prompt prefix. Extraction stops breeding duplicates and starts extending the graph: new material gets linked to existing nodes with `supports` and `supersedes` edges through the canonical deduplication mechanism. What other systems assign to a dedicated curator agent happens here by filling the main pipeline, without a second agent and without a second logic.

![The relations tab of an observation: a Supersedes edge points to the replaced formulation, a Related edge to the budget fact](memory-entity-card.png "This is what consolidation looks like: the new observation is linked to its evidence fact and marks which old record it supersedes")

The experience contour is built differently, and there is a hard reason for that. Everything in a turn's execution journal is already structured: tool names sit in `metadata.tool_calls`, and the ids of the entities the calls touched are collected recursively from arguments and results under `entity_id`/`entity_ids` keys. The runtime extracts them without any model, adds the first 400 characters of the agent's answer, and writes an experience fact with `related_to` edges to the affected entities. The agent's biography cannot depend on how a model interprets its own actions — it is assembled from logs.

## How memory is read

Recall is hybrid search over the graph, and it is easiest to show on a single query. Take the one in the debugger screenshot below: "What matters to TekhnoDar when choosing a platform?" The query is executed by four independent channels — in the code they are literally called arms. Why four mediocre arms instead of one good one? Their errors are different and barely correlate, which is exactly what the fusion needs.

The full-text arm is ordinary Postgres FTS ranked by `ts_rank`. It finds the records where "TekhnoDar" and "platform" appear verbatim, and that is where its job ends.

The semantic arm looks for what is close in meaning — say, "painful previous adoption", where the word "platform" never appears. It comes with a subtlety that trips up nearly everyone building hybrid search. Vector similarity is never zero: however garbage the query is, a nearest vector always exists, and without a cutoff it takes the arm's first place. Our arm has a floor: a score below 0.1 discards the candidate entirely. The number can be argued with; the floor itself is mandatory.

The graph arm expands one or two hops out from the entities the first two found. The edge score:

```python
hop_weight = edge.confidence / (1.0 + max(edge.weight, 0.0)) / hop
```

Confidence in the relation lifts the neighbor, the weight acts as path cost, each hop attenuates. In our query TekhnoDar's budget is connected by an edge to the story of their burned adoption — and the edge drags it into the output even though nobody asked about adoption. The effect everything was built for.

The fourth arm stays silent in this query: there is no time window in it. When there is one ("what happened last week"), it selects records whose `occurred_start`/`occurred_end` overlap the window — when the event happened in reality, not when it was written down. The score decays linearly from freshest to oldest. Width and depth of all arms are set by the budget: `narrow` — 8 candidates and 1 hop, `standard` — 16 and 2, `wide` — 32 and 2.

The fusion is the one place in the system where we invented nothing. RRF, reciprocal rank fusion with k=60, the canonical configuration from the original paper: a record's score is the sum of `1/(60 + rank)` across all arms where it appeared. Normalizing the scores themselves is impossible — the scales are incommensurable, `ts_rank` lives in one unit system, cosine similarity in another, graph score in a third. Ranks, though, can be compared. A record found by several arms amplifies itself, with no tuner weights.

After fusion there are three passes. First, same-name merging: the analysis sometimes creates copies of a fact as different entities, and three identical rows in the output are always noise. Only exact matches of the normalized name plus type merge, no fuzzy matching — fuzzy would merge two different "Alexandrovs" into one, and that is an error you cannot unwind later. Then cross-encoder reranking over a pool of `width × 2` candidates (the model runs in-process, on our own inference) and the superseded-observation filter, covered in the corrections section.

![The recall debugger in the flow editor: records matched by the probe query, with their types and arrival channels](memory-recall-debugger.png "Probing 'What matters to TekhnoDar when choosing a platform?' before the agent runs: facts and observations with the record type and arrival channel")

When the response is assembled, mental models go first — crystallized experience outweighs raw facts. The token-budget trimming counts a record's cost as content tokens plus name tokens plus 16 tokens of per-item overhead, source excerpts included; the default budget is 2048 tokens, and at least one record always makes it into the response. Observations include `evidence_entity_ids` — the ids of evidence facts along `supports` edges — and with the `include_source` flag, a piece of the original note up to 1200 characters. In the dialogue the agent grounds itself in sources: "I remember, and here is where it came from". In the runtime itself the memory block is additionally capped at 4000 characters and enters the context with priority 10, with the bank's mission repeated in its first line.

## Correcting without erasing

A month ago the agent recorded the observation "first impression: TekhnoDar is not ready for a budget". Then it turned out a budget of up to 1 million rubles had been allocated, with the CFO in the loop. Deleting the old record means losing history: for a week the agent wrote emails based on the old impression, and without it the logic of those emails cannot be reconstructed. Keeping both means the agent will be confused.

Our option: the new formulation supersedes the old one with a `supersedes` edge, which extraction places itself when it spots a contradiction among the `known_entities`. At read time an observation with an incoming `supersedes` edge is dropped, so only the current version enters recall. Everything remains in the graph, and a human in Networkle can see how the understanding of the deal changed.

Here a correction to the first version of this very article — back then we wrote that only the contradictions "the pipeline cannot resolve itself" go to a human. That was wrong, and it is good that it was wrong. A `memory_contradiction` card in the suggestions feed is created for every `supersedes` edge applied in a bank: a human double-checks the machine's decision after the fact and can restore the old formulation or rewrite both. The cards are idempotent per observation pair, so the feed has no duplicates. This costs human time — a bank of a few hundred records yields a couple of such cards a week, and someone has to work through them. The decision can be argued with, and we argue among ourselves: on the one hand an agent should not rewrite its own past unsupervised, on the other — as banks grow we will need triage, and we do not yet know what kind.

![The memory graph: client clusters stitched together by generalizing mental models — 33 records and 54 relations](memory-graph-3d.png "Three client clusters connected by the model 'A pilot removes the fear of adoption' — memory that generalizes experience across deals")

## Whose memory it is

The sales assistant is corresponding in parallel with Dmitry from TekhnoDar and a buyer from another company. "Dmitry responds faster to emails with numbers" is memory about Dmitry, and it has no business in the dialogue with the other buyer. That is why it lives not in the shared bank but in Dmitry's personal space: it enters the read fan only when he himself is the counterpart — `subject_user_id` is what does this. The shared material accumulates in the agent's bank, and facts stamped with a session are visible inside it alone — execution filters them by the request's `session_id` through `scope_visible`.

Accidental leakage is half the problem; the other half is deliberate. The easiest way to read someone else's memory is to slip their identifier into the request: where the scope is passed as a parameter, that is one line of curl. Here no such parameter exists — scopes are carried by a propagation envelope under HMAC from service to service, and there is nothing for the client to forge. On top of that every record is checked with OpenFGA permissions right inside the recall arms.

## Memory on the canvas and in the chat

Memory sits on the flow canvas as an ordinary resource next to the LLM nodes. Connected — the node has memory. Not connected — it does not, and that is a principled stance: memory does not appear on an agent by itself, someone has to place it on the diagram by hand. The most interesting setting is `freshness_days` — if the agent need not remember beyond two weeks, the freshness window is set right here, and the temporal arm from the previous section is always at work. Several banks on one agent are distinguished by space names (`memory.<slug>` in the context registry), and two memories do not hang on one node — that is a configuration error.

![The 'Sales Assistant' flow canvas: the memory resource next to the intake, search, and draft-reply nodes](memory-resource-canvas.png "Memory on the diagram is the same kind of resource as a model or a knowledge base; the entire configuration is in plain sight")

The fact of recall itself is streamed into the execution's A2A channel: the chat shows a live "agent is recalling" chip with the number of hits, a per-channel breakdown, the three best records, and the duration in milliseconds. There is a less visible detail too. Inside a single node run the agent loop rebuilds the context on every iteration with the same query, so the chip is deduplicated — the user sees one per query rather than a stack of identical ones. Memory writes are visible in the stream just as reads are.

## Check memory from a different client over MCP

Start a fresh chat and [connect your agent via MCP](/documentation/en/mcp/). Choose the project recall preset and restrict access to one bank. Ask who suggested moving the delivery of order 417 and when it should ship. Ask for the note that supports the answer. Starting in a new chat tests whether the agent can find the decision without the previous conversation.

If the date in your task differs, choose **Recall decisions about a task** and provide the ID of the task assigned to you. The agent can compare the current deadline with the recorded decision. This preset cannot change deadlines.

## The price and the places where it breaks

Writing is not free: every note is an extraction model call plus a recall before it. On an active agent this is a noticeable share of its token budget, and for one-shot operations like "translate this text" memory is dead weight. Our current criterion is simple: if the agent will meet the counterpart even once more, memory pays off.

Writing is not instant. The processing pipeline is asynchronous, and a fact becomes available for recall seconds to minutes after the turn. Within one dialogue this hardly matters — the window cursor covers it — but two parallel dialogues with the same client can briefly see different memory. We judged this acceptable and have not yet found a reason to reconsider, though we keep the "client writes to the messenger and to email at the same time" case in mind.

Memory quality is bound by extraction quality. The pipeline sometimes writes a fact too broadly or attaches an edge to the wrong node, and on demo data this is visible to the naked eye. That is why the cards are open to humans, and why contradiction suggestions run in production rather than sitting in a roadmap.

If you want to stress-test the system, here is the experiment we find most interesting: open the demo, find the memory bank in Networkle, and try to break recall with a question the agent has no answer to yet. Recall on empty ground is the most delicate part of the system, and we know less about it than about everything else combined.
