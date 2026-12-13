# Variable Secret Policy

`platform-variable-secret-policy` is imported from `@platform/lib/components/variables/platform-variable-secret-policy.js`. Contract sources: `core/frontend/static/lib/components/variables/platform-variable-secret-policy.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for variable secret policy. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-variable-secret-policy` for the variable secret policy interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/variables/platform-variable-secret-policy.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-variable-secret-policy` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `secret`, `sharedForExecution`, `readonly`, `disabled`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-variable-secret-policy');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-variable-secret-policy/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-secret-policy/playwright.spec.py -v
```
