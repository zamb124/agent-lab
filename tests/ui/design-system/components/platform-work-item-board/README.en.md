# Work Item Board

`platform-work-item-board` is imported from `@platform/lib/components/platform-work-item-board.js`. Contract sources: `core/frontend/static/lib/components/platform-work-item-board.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-task-surfaces.spec.ts`.

## Purpose

The component provides the shared platform interface for work item board. The implementation renders a `platform-work-item-row` and its related child elements.

## When to use

- Use `platform-work-item-board` for the work item board interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-work-item-board.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-work-item-board` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `items`, `selectedWorkItemId`.
- Internal render state: `_dragOverState`.
- DOM events emitted by the implementation: `work-item-changed`, `work-item-open`.
- Significant rendered elements: `platform-work-item-row`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Space opens a task once. Pending and error states stay with their respective cards.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `aria-busy`, `role`, role `status`, role `alert`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-work-item-board');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-task-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-board/playwright.spec.py -v
```
