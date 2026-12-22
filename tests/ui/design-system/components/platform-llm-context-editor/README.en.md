# Llm Context Editor

`platform-llm-context-editor` is imported from `@platform/lib/components/llm/llm-context-editor.js`. Contract sources: `core/frontend/static/lib/components/llm/llm-context-editor.ts`, `manifest.yaml`, and `tests/frontend_core/browser/flows/llm-context-editor.spec.ts`.

## Purpose

The component provides the shared platform interface for llm context editor. The implementation renders a `platform-field` and its related child elements.

## When to use

- Use `platform-llm-context-editor` for the llm context editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/llm/llm-context-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-llm-context-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `config`, `resolved`, `profiles`, `budgets`, `compact`, `clearable`, `display`, `gap`, `margin`, `color`.
- Internal render state: `_advanced`.
- DOM events emitted by the implementation: `change`, `clear`.
- Significant rendered elements: `platform-field`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The editor is tested for mode changes, inherited token budgets and enabling reranking.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-llm-context-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/flows/llm-context-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-llm-context-editor/playwright.spec.py -v
```
