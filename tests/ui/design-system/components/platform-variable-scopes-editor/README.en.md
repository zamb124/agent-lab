# Variable Scopes Editor

`platform-variable-scopes-editor` is imported from `@platform/lib/components/variables/platform-variable-scopes-editor.js`. Contract sources: `core/frontend/static/lib/components/variables/platform-variable-scopes-editor.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Purpose

The component provides the shared platform interface for variable scopes editor. The implementation renders a `platform-button` and its related child elements.

## When to use

- Use `platform-variable-scopes-editor` for the variable scopes editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/variables/platform-variable-scopes-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-variable-scopes-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `scopes`, `readonly`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `platform-button`, `platform-field`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Changing the second scope clears its old reference and leaves the first scope intact.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-variable-scopes-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-scopes-editor/playwright.spec.py -v
```
