---
name: networkle-graph
description: NetWorkle relationship graph — list/delete relationships, relationship types, related neighborhood, shortest path.
allowed-tools: networkle_list_relationships networkle_delete_relationship networkle_list_relationship_types networkle_entity_related networkle_shortest_path
---

# NetWorkle graph

## Goal

Navigate and maintain NetWorkle relationship edges (not the 3d/mindmap UI chrome).

## Procedure

1. Types catalog — `networkle_list_relationship_types` when choosing `relationship_type`.
2. Edges for an entity — `networkle_list_relationships(entity_id=…)`.
3. Remove a wrong edge — `networkle_delete_relationship(relationship_id)` after confirmation.
4. One-hop neighborhood — `networkle_entity_related(entity_id, direction=both|incoming|outgoing)`.
5. Path between two nodes — `networkle_shortest_path(from_entity_id, to_entity_id)`.
6. Creating a new edge — load `networkle-entities` → `networkle_create_relationship`.

## Rules

- Never invent `relationship_id` / `entity_id`.
- Graph 3d / mindmap visualization is UI-only — do not claim to open canvas tools.
