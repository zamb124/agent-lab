# Data Table Host

`platform-data-table-host` is imported from `@platform/lib/components/platform-data-table-host.js`. Contract sources: `core/frontend/static/lib/components/platform-data-table-host.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-table-editing.spec.ts`.

## Purpose

The component provides the shared platform interface for data table host. The implementation renders a `platform-button` and its related child elements.

## When to use

- Use `platform-data-table-host` for the data table host interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-data-table-host.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-data-table-host` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `openConfig`, `fileId`, `tableName`, `viewMode`, `pageSize`, `interaction`, `chrome`, `suspended`.
- Internal render state: `_schema`, `_rows`, `_nextCursor`, `_hasMore`, `_loading`, `_error`, `_columnFilters`, `_draftColumnName`, `_draftColumnType`, `_draftTableName`, `_showAddColumn`, `_showAddTable`, `_editing`, `_formError`, `_deletingRowId`, `_exporting`.
- Public methods: `showAddColumn`, `showAddTable`.
- DOM events emitted by the implementation: `data-table-schema`, `editor-error`, `document-state`.
- Significant rendered elements: `platform-button`, `platform-icon`, `platform-field`, `input`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Row reordering preserves the draft and selection. Escape restores cell focus and late results cannot replace newer rows.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`, `Enter`, `Tab`, `F2`; this is its keyboard contract. Template accessibility is expressed through `aria-label`, `aria-pressed`, `aria-hidden`, `tabindex`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-data-table-host');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-table-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-data-table-host/playwright.spec.py -v
```
