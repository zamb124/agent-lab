# Llm Config Editor

`platform-llm-config-editor` is imported from `@platform/lib/components/llm/llm-config-editor.js`. Contract sources: `core/frontend/static/lib/components/llm/llm-config-editor.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for llm config editor. The implementation renders a `platform-llm-config-editor` and its related child elements.

## When to use

- Use `platform-llm-config-editor` for the llm config editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/llm/llm-config-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-llm-config-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `config`, `capability`, `providerCatalog`, `platformModel`, `costOrigin`, `providerFixed`, `clearable`, `readOnly`.
- The `connection` slot lets the company settings page supply a saved key selector.
- DOM events emitted by the implementation: `change`, `clear-override`.
- Significant rendered elements: `platform-llm-config-editor`, `platform-field`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Both model selectors use the provider catalog and handle empty results.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-llm-config-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/ui/design-system/components/platform-llm-config-editor/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-llm-config-editor/playwright.spec.py -v
```
