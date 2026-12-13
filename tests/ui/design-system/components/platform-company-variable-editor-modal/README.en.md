# Company Variable Editor Modal

`platform-company-variable-editor-modal` is imported from `@platform/lib/components/variables/platform-company-variable-editor-modal.js`. Contract sources: `core/frontend/static/lib/components/variables/platform-company-variable-editor-modal.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for company variable editor modal. The implementation renders a `platform-field` and its related child elements.

## When to use

- Use `platform-company-variable-editor-modal` for the company variable editor modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/variables/platform-company-variable-editor-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-company-variable-editor-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `variableKey`.
- Internal render state: `_key`, `_title`, `_description`, `_order`, `_groups`, `_public`, `_secret`, `_sharedForExecution`, `_payload`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-field`, `platform-variable-value-editor`, `platform-variable-scopes-editor`, `platform-variable-secret-policy`, `platform-variable-resolve-preview`.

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
const element = document.createElement('platform-company-variable-editor-modal');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-company-variable-editor-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-company-variable-editor-modal/playwright.spec.py -v
```
