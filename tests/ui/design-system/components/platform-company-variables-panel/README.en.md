# Company Variables Panel

`platform-company-variables-panel` is imported from `@platform/lib/components/variables/platform-company-variables-panel.js`. Contract sources: `core/frontend/static/lib/components/variables/platform-company-variables-panel.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Purpose

The component provides the shared platform interface for company variables panel. The implementation renders a `platform-button` and its related child elements.

## When to use

- Use `platform-company-variables-panel` for the company variables panel interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/variables/platform-company-variables-panel.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-company-variables-panel` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `compact`, `showHelp`.
- Internal render state: `_historyKey`, `_historyItems`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-button`, `platform-icon`, `platform-spinner`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Secrets stay hidden and actions follow their key when rows move.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-company-variables-panel');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-company-variables-panel/playwright.spec.py -v
```
