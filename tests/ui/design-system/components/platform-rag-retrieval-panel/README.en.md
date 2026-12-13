# Rag Retrieval Panel

`platform-rag-retrieval-panel` is imported from `@platform/lib/components/rag/platform-rag-retrieval-panel.js`. Contract sources: `core/frontend/static/lib/components/rag/platform-rag-retrieval-panel.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for rag retrieval panel. The implementation renders a `platform-field` and its related child elements.

## When to use

- Use `platform-rag-retrieval-panel` for the rag retrieval panel interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/rag/platform-rag-retrieval-panel.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-rag-retrieval-panel` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `platformDefaults`, `disabled`, `showPlatformDefaultsToggle`, `compact`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `platform-field`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-rag-retrieval-panel');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-rag-retrieval-panel/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-rag-retrieval-panel/playwright.spec.py -v
```
