---
title: "The anatomy of agent memory: how it is written, read, and corrected"
summary: "An engineering walkthrough of agent memory in {platformName}: a graph instead of a vector archive, consolidation through the note-processing pipeline, hybrid recall with four retrieval arms, and supersession without deletion. Real numbers from the code, screenshots from a live stack."
date: 2026-02-10
updated: 2026-02-10
author: "{platformName} Team"
tags: [ai-agents, memory, crm, flows, architecture]
cover: cover.png
---

Memory is what separates a working agent from a demo agent. Without it every dialogue starts from a blank page, and by the second week of negotiations with a client that becomes a catastrophe. This article describes the memory design in {platformName} as thoroughly as internal engineering documents usually do: the data model, the write path, the read path, and error correction — with real numbers from the code and screenshots of a live stack. No marketing promises, only mechanics.

## Why the obvious solutions do not work

The first idea that comes to mind is keeping the entire conversation in the context window. It breaks twice: the window grows linearly more expensive with dialogue length, and the model's attention to the middle of long contexts degrades — a fact from the middle of a month of negotiations is physically "not noticed" by the model.

The second idea is a vector archive: store chunks of dialogues in an embedding store and retrieve by proximity. This is what most demos do. The archive quickly turns into a dump: the same thought lies there in dozens of paraphrased copies, outdated facts are indistinguishable from current ones, and a record cannot be corrected — only supplemented with yet another one. Worse, a human cannot open such memory and check what the agent "thinks" about a client.

The third is model-generated summaries: periodically compressing history into text. Provenance is lost: after a month it is impossible to tell where "the client is not ready for a budget" came from — an email, or the model's imagination during yet another recompression.

We arrived at a different design: memory is a graph of typed records inside the CRM, writing goes through a processing pipeline, reading is hybrid search across four independent channels, and corrections happen through supersession without deletion. Let us take each part apart.

## The data model: three kinds of records and typed edges

An agent memory bank is an ordinary space in Networkle — our graph-based service for storing entities and information — created from the `agent_memory` template. In our example it is called `sales-assistant-memory` — the memory of a sales assistant. Records come in three types.

**Fact** — a statement about the world: "At TekhnoDar decisions are made collectively", "Dmitry Kozlov asks for materials before Thursday". Facts have an `experience` subtype — records of the agent's own actions: "Sent Dmitry the calculation for 24 stores". The difference is fundamental: facts about the world are learned from outside, while experience is the agent's biography.

**Observation** — a working hypothesis with a confidence note: "TekhnoDar responds faster to emails with numbers — verified three times". An observation honestly differs from a fact in that it can be refuted.

**Mental model** — a crystallized answer to a recurring question: "How to sell to TekhnoDar? With numbers and cost of ownership". This is the densest experience the agent has, and when memory is read, models always go to the top of the response — more on that below.

Records are connected by typed edges: `supports` — from an observation to its evidence fact, `supersedes` — from a new formulation to the one it replaces, `related_to` — associative links. Edges carry weight and confidence, and both participate in read-time scoring.

![The memory bank feed: mental models and observations are ordinary graph entities that can be opened and edited by hand](memory-feed.png "The sales assistant's memory bank in Networkle: every record is a card with a type, text, and relations")

Why a graph inside the CRM rather than a dedicated store? This is one of the least obvious decisions in the system. The CRM already hosts note processing, deduplication, OpenFGA permissions, and the card and graph UI. Memory placed there gets all of this machinery for free — and, more importantly, a human looks at the agent's memory with the same eyes they use for managers' working notes. A separate store would mean a second, stripped-down copy of this entire contour.

## Writing: a turn becomes a note, a note becomes graph

The write path begins after the agent's turn completes — importantly, not inside the LLM loop. The runtime renders the closed prefix of the context window (pairs of "role: text") and sends it to the bank as a short note. Writing runs as a durable activity: if retain fails, the turn that already answered is not rolled back — memory catches up later.

Two engineering details without which this falls apart under retries. First, idempotency: the write key is a sha256 of `session_id, node_id, cursor, content`, so retrying the same window chunk does not create a second note. Second, a per-node cursor `agent-memory:{node_id}`: the runtime stores in the execution state a mark of which part of the window has already been written, and the next turn writes only the delta. Otherwise every turn would rewrite the entire history.

Now the interesting part. The agent's note enters the same processing pipeline that handles managers' notes in the CRM — the same extraction LLM, the same entity-type and relationship-type prompts. But in a memory bank the pipeline takes an extra step that ordinary spaces do not have: before analyzing, it reads the relevant memory.

The mechanics are these. The new note's text (the first 2000 characters) is sent as a recall query with a narrow budget — `narrow`, 8 candidates, graph depth of 1 hop. The facts and observations found are injected into the extraction prompt as `known_entities` — "here is what you already know". The bank's mission — a formulation of what this memory is for — goes into the prompt prefix. The result: extraction does not breed duplicates but extends the graph, linking new material to existing nodes with `supports` and `supersedes` edges through the canonical deduplication mechanism. Memory consolidation — what other systems assign to a dedicated "curator agent" — happens here by filling the main analysis pipeline, without a second agent and without a second logic.

![The relations tab of an observation: a Supersedes edge points to the replaced formulation, a Related edge to the budget fact](memory-entity-card.png "This is what consolidation looks like: the new observation is linked to its evidence fact and marks which old record it supersedes")

The experience contour works separately. Everything in a turn's execution journal is already structured: tool names, ids of the entities the calls touched. The runtime extracts them without any model and writes an experience fact with `related_to` edges to the affected entities. LLM extraction is unnecessary here in principle — and this is the only honest way: the agent's biography cannot be trusted to a model's interpretation, it must be assembled from factual logs.

## Reading: four hands of one request

Recall is hybrid search over the graph, and its design deserves a close look. A single recall call launches four independent "hands":

**Full-text.** Ordinary Postgres FTS ranked by `ts_rank`. Finds exact formulations — names, terms, numbers.

**Semantics.** Vector proximity over embeddings. There is a subtlety here that we met in practice: vector similarity is never zero. However garbage the query is, a nearest vector always exists, and without a cutoff it takes the hand's first place — the fusion passes noise off as memory. That is why the semantic hand has an honest floor: a score below 0.1 discards the candidate entirely.

**Graph.** Starting from the entities found by the first two hands, the graph hand expands one or two hops. An edge's score is computed as `confidence / (1 + weight) / hop`: confidence in the relation lifts the neighbor, the edge weight acts as path cost, and each hop attenuates. So the agent recalls not only what was asked about but also what relates to it — TekhnoDar's budget pulls along the story of their burned previous CRM adoption, because an edge connects them.

**Time.** Memory records carry `occurred_start` and `occurred_end` — when the event happened, not when it was written down. If the query includes a time window ("what happened last week"), the fourth hand selects records overlapping the window, with linearly decaying scores.

The hands' width and depth depend on the query budget: `narrow` — 8 candidates and 1 hop, `standard` — 16 and 2, `wide` — 32 and 2.

Then the four hands are fused with RRF — reciprocal rank fusion with k=60: a record's score is the sum of `1/(60 + rank)` across all hands where it appeared. Why RRF rather than score normalization? Because the hands' scales are incommensurable: `ts_rank` lives in one unit system, cosine similarity in another, graph score in a third — there is no honest way to normalize them, but ranks can be compared. A side benefit: a record found by several hands at once is honestly amplified.

After fusion, three final passes. Same-name deduplication — the analysis sometimes creates copies of a fact as different entities; only exact matches of the normalized name merge, no fuzzy: namesakes with different spelling remain different records, and that is deliberate. Cross-encoder reranking over a pool of `width × 2` candidates. And the superseded-observation filter — covered in the next section.

![The recall debugger in the flow editor: records matched by the probe query, with their types and arrival channels](memory-recall-debugger.png "Probing 'What matters to TekhnoDar when choosing a platform?' before the agent runs: facts and observations with the record type and arrival channel")

Two more details in response assembly. Mental models always go first — crystallized experience matters more than raw facts. And the token-budget trimming is honest: a record's cost is counted as content tokens plus name tokens plus 16 tokens of per-item overhead, source excerpts included; the default budget is 2048 tokens. Observations include `evidence_entity_ids` in the response — ids of evidence facts along `supports` edges — and with the `include_source` flag, a piece of the original note up to 1200 characters. The agent answers not "I remember that" but "I remember that, and here is where from".

## Correcting without erasing

A month ago the agent recorded the observation "First impression: TekhnoDar is not ready for a budget". Then it turned out a budget of up to 1 million rubles had been allocated, with the CFO in the loop. What should memory do?

Deleting the old record means losing history: a week ago the agent wrote emails based on the old impression, and without it their logic cannot be reconstructed. Keeping both means the agent will be confused. Our option: the new formulation supersedes the old one with a `supersedes` edge. At read time, an observation with an incoming `supersedes` edge is dropped — only the current version enters recall. Everything remains in the graph: you can see how the understanding of the deal changed over time.

Contradictions the pipeline cannot resolve itself go to a human — the Networkle feed shows a suggestion of type `memory_contradiction` linking both records. The revision is done by a person, by hand. This is a deliberate decision, and it can be argued with: we believe an agent should not silently rewrite its own past. The cost — a bank of a few hundred records produces a couple of such suggestions a week, and someone has to triage them.

![The memory graph: client clusters stitched together by generalizing mental models — 33 records and 54 relations](memory-graph-3d.png "Three client clusters connected by the model 'A pilot removes the fear of adoption' — memory that generalizes experience across deals")

## Whose memory is it: the scopes triad

One question remains that most memory implementations pass over in silence: whose memory it is and who can see it. In {platformName} every record carries a triad of scopes — agent, user, session.

Here is how it works. The bank in the examples above is agent-level memory: shared across all of its dialogues. But at recall time the counterpart's personal space (`subject_user_id`) is added to the fan of spaces — that is where memory about the specific person lives: their preferences, their history. Finally, facts stamped with a session are eternal but visible only inside their session — execution filters them by the request's `session_id` through `scope_visible`. And the readability of every record is additionally checked with OpenFGA permissions inside each recall hand — memory does not punch through the access perimeter.

The practical meaning: the agent does not mix one counterpart with another, facts from a private conversation do not surface in someone else's dialogue, and the agent's general expertise accumulates in the shared bank.

## Memory as a resource on the canvas

Wiring memory in looks mundane, and that is its honesty: on the flow canvas it is a resource with an explicit space name, sitting next to the LLM nodes. The resource merges across the flow, branch, and node layers by the general resource rules; a node without the resource has no memory at all, and two different memories on one node are a configuration error. There can be several banks: multi-bank is an intended scenario, and context sources are unambiguously distinguished by space names.

![The 'Sales Assistant' flow canvas: the memory resource next to the intake, search, and draft-reply nodes](memory-resource-canvas.png "Memory on the diagram — the same kind of resource as a model or a knowledge base: no hidden magic outside the canvas")

The final touch of transparency: the fact of recall is streamed into the execution's A2A channel — the chat shows a live "agent is recalling" chip with the matched records. The user does not have to guess where the agent got what it says.

## The honest price

Now for what this costs and where it does not work.

Writing is not free: every note is an extraction model call plus a recall before it. On an active agent this is a noticeable share of its token budget, and for one-shot operations — "translate this text", "merge this table" — memory is dead weight. Our current criterion: if the agent will meet the counterpart even once more, memory already pays off.

Writing is not instant. The processing pipeline is asynchronous, and a fact becomes available for recall seconds to minutes after the turn. Within one dialogue this does not matter — the window cursor covers it — but two parallel dialogues with the same client can briefly see different memory. We consider this acceptable and have not yet found a reason to reconsider.

Memory quality is bound by extraction quality. The pipeline sometimes writes a fact too broadly or attaches an edge to the wrong node — on demo data this is visible to the naked eye. That is exactly why the cards are open to humans, and why contradiction suggestions exist as a mechanism rather than a roadmap item.

The next step is yours: open the demo, find the memory bank in Networkle, and try to break recall with a question the agent has no answer to yet. What does it answer — and what did you expect? We are genuinely curious: recall on empty ground is the most delicate part of the system.
