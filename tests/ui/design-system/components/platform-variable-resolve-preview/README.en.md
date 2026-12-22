# Variable Resolve Preview

`platform-variable-resolve-preview` is imported from `@platform/lib/components/variables/platform-variable-resolve-preview.js`. Contract sources: `core/frontend/static/lib/components/variables/platform-variable-resolve-preview.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Purpose

The component provides the shared platform interface for variable resolve preview. The implementation renders a `platform-field` and its related child elements.

## When to use

- Use `platform-variable-resolve-preview` for the variable resolve preview interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/variables/platform-variable-resolve-preview.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-variable-resolve-preview` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `variableKey`.
- Internal render state: `_userId`, `_namespace`, `_channel`, `_items`, `_loading`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-field`, `platform-button`, `platform-spinner`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Only the latest context can supply values. Switching companies clears the preview.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-variable-resolve-preview');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-resolve-preview/playwright.spec.py -v
```
