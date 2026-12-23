---
name: inference-platform
description: Guide users through local model availability, deployment and selection in AI Router. Load for questions about local speech, embeddings or reranking.
---

# Local models in AI Router

## Procedure

1. Check the selected company and task. Use the catalog in `/ai-router` to identify the model and supported methods. Speech recognition (STT), synthesis (TTS), voice activity detection (VAD), embeddings and reranking each require a compatible model.
2. For company provider settings, use `/ai-router/providers`. For a change limited to one Flow, open its voice settings and check the STT model, TTS model and voice independently. Verify voice compatibility after changing the synthesis model.
3. Only an administrator of the `system` company can manage local deployments in `/ai-router/models`. If the user lacks access, direct them to that administrator with the model ID, task and visible status. Do not suggest changing company defaults to fix a deployment.
4. Use the displayed readiness and error details. A model can be installed before it is available for requests. During a replacement, both revisions may require memory. Never infer free GPU memory from the catalog.
5. Load root `docs-knowledge` for platform instructions. For application code, use `core.ai` through AI Router. Never give a direct runtime endpoint.

## Capability boundary

This skill unlocks no operational tools. Give UI instructions and never claim that a model or setting changed. Do not request API keys, infrastructure credentials or secret configuration values.
