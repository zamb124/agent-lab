# Variable Value Editor

`platform-variable-value-editor` is imported from `@platform/lib/components/variables/platform-variable-value-editor.js`. Contract sources: `core/frontend/static/lib/components/variables/platform-variable-value-editor.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Purpose

The component provides the shared platform interface for variable value editor. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-variable-value-editor` for the variable value editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/variables/platform-variable-value-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-variable-value-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `valueKind`, `value`, `expression`, `readonly`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `button`, `platform-field`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Switching between literal and expression preserves both drafts. One edit emits one event.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-variable-value-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-value-editor/playwright.spec.py -v
```
