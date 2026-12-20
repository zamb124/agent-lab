# File Table

`platform-file-table` is imported from `@platform/lib/components/platform-file-table.js`. Contract sources: `core/frontend/static/lib/components/platform-file-table.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for file table. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-file-table` for the file table interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-file-table.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-file-table` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `columns`, `sortKey`, `sortDir`, `selectable`, `someSelected`, `allSelected`, `ariaLabel`.
- DOM events emitted by the implementation: `sort-change`, `select-all-toggle`.
- Significant rendered elements: `platform-icon`, `input`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The header buttons sort on Enter and Space. `aria-sort` marks the active column. `someSelected` gives the select-all checkbox its mixed state.

## Keyboard and accessibility

The table uses `role="table"`. Tab visits the available buttons and checkboxes. Non-sortable headers remain plain text.

## Mobile

The implementation contains responsive rules for `(max-width: 767px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-file-table');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-table/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-table/playwright.spec.py -v
```
