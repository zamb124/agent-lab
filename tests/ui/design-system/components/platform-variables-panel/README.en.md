# Variables Panel

`platform-variables-panel` is imported from `@platform/lib/components/platform-variables-panel.js`. Contract sources: `core/frontend/static/lib/components/platform-variables-panel.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Purpose

The component provides the shared platform interface for variables panel. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-variables-panel` for the variables panel interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-variables-panel.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-variables-panel` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `variables`, `readonly`, `compact`, `sectionTitle`.
- DOM events emitted by the implementation: `variables-change`.
- Significant rendered elements: `button`, `platform-icon`, `platform-field`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- A draft stays with its key when a neighbor appears. Read-only mode masks secret values.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-pressed`, `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-variables-panel');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-variables-panel/playwright.spec.py -v
```
