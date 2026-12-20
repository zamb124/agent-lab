# File Card

`platform-file-card` is imported from `@platform/lib/components/platform-file-card.js`. Contract sources: `core/frontend/static/lib/components/platform-file-card.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for file card. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-file-card` for the file card interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-file-card.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-file-card` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `action`, `fileName`, `mimeType`, `fileSize`, `sizeLabel`, `dateLabel`, `retentionLabel`, `typeLabel`, `selected`, `dropTarget`, `itemKind`, `itemKey`, `indexStatus`, `indexStatusLabel`, `hintIcon`, `hintIconLabel`.
- DOM events emitted by the implementation: `open`, `activate`, `row-dragover`, `row-dragleave`, `row-drop`.
- Significant rendered elements: `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Folder display, size label and drop target](../../../../frontend_core/browser/components/platform-file-card.spec.ts).

## Keyboard and accessibility

The file name is a button. Enter or Space emits `open` by default. With `action="browse"`, click or Space selects and Enter or double-click emits `activate`. With `action="preview"` the name is static. Actions in the `actions` slot stay independent.

[Shared interaction test](../../../../frontend_core/browser/components/file-entry.spec.ts)

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-file-card');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-card/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-card/playwright.spec.py -v
```
