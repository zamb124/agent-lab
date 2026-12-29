# History and compaction

## Purpose

`platform-llm-compaction-editor` helps leave room for a reply as a conversation grows. An agent can shorten older file listings first and summarize earlier discussions later. The original conversation remains available.

## When to use

Use the shared `platform-llm-context-editor` to configure history for a company, a specific flow, a graph resource or a model node.

## When not to use

Send the source document to the appropriate operation for Markdown conversion or exact field extraction. A conversation summary may omit individual details.

## Public contract

- `config` holds local changes. `resolved` provides inherited values. Omitting `rules` inherits the parent list. An empty array clears the list.
- `models` contains provider groups from the `llm_summarize` catalog. `locked` enforces the company choice. `company` exposes the lock control.
- The `change` event carries `detail.config`. The parent updates its draft and saves through the settings operation. The editor makes no model calls.

## Variants and states

The `default` example leaves 11,008 of 12,288 tokens for input. Open the settings to compare two rules. The first trims results at 60%. The second updates the summary at 80% or after 24 completed turns. The model receives six recent messages verbatim when space permits. Actual thresholds adapt to the selected model.

Select “Try an example” to estimate usage without generation. Change either window, select a scenario and choose “Recalculate”. The estimate uses synthetic data and leaves the settings unchanged.

## Keyboard and accessibility

Press Tab to reach the settings button and Enter to expand. Text labels identify the active mode and rule thresholds. A meter shows the share of the window reserved for input. The rule editor offers buttons for reordering.

## Mobile

On narrow screens the model picker and numeric inputs stack. Pick a metric first and set its threshold below.

## Short example

```ts
import '@platform/lib/components/llm/llm-compaction-editor.js';

html`<platform-llm-compaction-editor
    .config=${draft} .resolved=${parent} .models=${summaryModels}
    .locked=${modelLocked}
    @change=${(event) => updateDraft(event.detail.config)}
></platform-llm-compaction-editor>`
```

## Visual demonstration

The first frame shows the current mode. In the expanded view compare both thresholds, the number of recent messages and the length of the summary.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/flows/llm-context-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-llm-compaction-editor/playwright.spec.py -q
```
