# Work Item Row

`platform-work-item-row` is imported from `@platform/lib/components/platform-work-item-row.js`. Contract sources: `core/frontend/static/lib/components/platform-work-item-row.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for work item row. The implementation renders a `platform-user-chip` and its related child elements.

## When to use

- Use `platform-work-item-row` for the work item row interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-work-item-row.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-work-item-row` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `item`, `workItemId`, `selected`, `showPreview`.
- Internal render state: `_loadedItem`.
- DOM events emitted by the implementation: `work-item-open`.
- Significant rendered elements: `platform-user-chip`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, ` `; this is its keyboard contract. Template accessibility is expressed through `role`, `tabindex`, role `button`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-work-item-row');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-row/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-row/playwright.spec.py -v
```
