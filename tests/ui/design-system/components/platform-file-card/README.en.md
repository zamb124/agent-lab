# File Card

`platform-file-card` is imported from `@platform/lib/components/platform-file-card.js`. Contract sources: `core/frontend/static/lib/components/platform-file-card.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-file-card.spec.ts`.

## Purpose

A card shows a file or folder in a grid. In an upload queue, `action="preview"` keeps the filename static and places status and progress below the name and size.

## When to use

- For files, supply `fileSize` in bytes. For folders, set `itemKind="catalog"` and provide a `sizeLabel`.
- Import `@platform/lib/components/platform-file-card.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-file-card` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `action`, `fileName`, `mimeType`, `fileSize`, `sizeLabel`, `dateLabel`, `retentionLabel`, `typeLabel`, `selected`, `selectable`, `checked`, `dropTarget`, `itemKind`, `itemKey`, `indexStatus`, `indexStatusLabel`, `hintIcon`, `hintIconLabel`.
- DOM events emitted by the implementation: `open`, `activate`, `select-toggle`, `row-dragover`, `row-dragleave`, `row-drop`.
- Significant rendered elements: `platform-icon`.

## Variants and states

- `default` shows a 245 KB PDF and its date.
- The `metadata` slot replaces size and date below the file name. The shared RAG and Flows list uses it for indexing status, chunk count and errors. In `preview`, only the action buttons respond to presses. See [document list tests](../../../../frontend_core/browser/flows/rag-resource-canvas.spec.ts).
- In `preview`, put the explanation and progress indicator in the `status` slot and a labelled button in `actions`. The form owns the operation and retry logic. See [Office upload tests](../../../../frontend_core/browser/office/document-upload.spec.ts).

Contract checks:

- [Folder display, size label and drop target](../../../../frontend_core/browser/components/platform-file-card.spec.ts).

## Keyboard and accessibility

The file name is a button. Enter or Space emits `open` by default. With `action="browse"`, click or Space selects and Enter or double-click emits `activate`. With `action="preview"` the name is static. Actions in the `actions` slot stay independent.

[Shared interaction test](../../../../frontend_core/browser/components/file-entry.spec.ts)

In browse mode `selected` identifies the inspected file. Set `selectable` to show a native checkbox and bind `checked` to the bulk selection. On `select-toggle`, use `detail.itemKey` and `detail.selected` as the requested state. Checking a file does not open it. Preview omits the checkbox.

## Mobile

On coarse pointers and devices without hover the checkbox label expands to the platform tap target. The card header wraps when space is limited.

## Short example

```js
const element = document.createElement('platform-file-card');
element.fileName = 'Supply agreement.pdf';
element.mimeType = 'application/pdf';
element.fileSize = 250880;
element.dateLabel = '12.05.2026';
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-file-card.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-card/playwright.spec.py -v
```
