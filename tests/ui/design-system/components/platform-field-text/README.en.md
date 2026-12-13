# Field Text

`platform-field-text` is imported from `@platform/lib/components/fields/platform-field-text.js`. Contract sources: `core/frontend/static/lib/components/fields/platform-field-text.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for field text. The implementation renders a `textarea` and its related child elements.

## When to use

- Use `platform-field-text` for the field text interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/fields/platform-field-text.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-field-text` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `mode`, `disabled`, `placeholder`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `textarea`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

There is no component-specific key handler; input and focus rely on the native `<textarea>`. The implementation declares no additional shortcuts. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-field-text');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-text/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-text/playwright.spec.py -v
```
