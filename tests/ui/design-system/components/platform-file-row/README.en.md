# File Row

`platform-file-row` is imported from `@platform/lib/components/platform-file-row.js`. Contract sources: `core/frontend/static/lib/components/platform-file-row.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-file-row.spec.ts`.

## Purpose

The component provides the shared platform interface for file row. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-file-row` for the file row interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-file-row.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-file-row` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `action`, `fileName`, `mimeType`, `fileSize`, `sizeLabel`, `dateLabel`, `retentionLabel`, `typeLabel`, `authorUserId`, `authorName`, `selected`, `selectable`, `checked`, `draggable`, `dropTarget`, `itemKind`, `itemKey`, `indexStatus`, `indexStatusLabel`, `hintIcon`, `hintIconLabel`.
- DOM events emitted by the implementation: `open`, `activate`, `select-toggle`, `row-dragstart`, `row-dragover`, `row-dragleave`, `row-drop`.
- Significant rendered elements: `platform-icon`, `input`, `platform-user-chip`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Folder row, size label and drop target](../../../../frontend_core/browser/components/platform-file-row.spec.ts).

## Keyboard and accessibility

The file name is a button. Enter or Space emits `open` by default. With `action="browse"`, click or Space selects and Enter or double-click emits `activate`. With `action="preview"` the name is static. Actions in the `actions` slot stay independent.

[Shared interaction test](../../../../frontend_core/browser/components/file-entry.spec.ts)

In browse mode `selected` identifies the inspected file. Set `selectable` to show a native checkbox and bind `checked` to the bulk selection. On `select-toggle`, use `detail.itemKey` and `detail.selected` as the requested state. Checking a file does not open it. Preview omits the checkbox.

## Mobile

On coarse pointers and devices without hover the checkbox label expands to the platform tap target. The table and row hide metadata columns at the same container widths of 57rem and 34rem.

## Short example

```js
const element = document.createElement('platform-file-row');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-file-row.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-row/playwright.spec.py -v
```
