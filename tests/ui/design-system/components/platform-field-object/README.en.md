# Field Object

`platform-field-object` is imported from `@platform/lib/components/fields/platform-field-object.js`. Contract sources: `core/frontend/static/lib/components/fields/platform-field-object.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for field object. The implementation renders a `textarea` and its related child elements.

## When to use

- Use `platform-field-object` for the field object interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/fields/platform-field-object.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-field-object` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `mode`, `disabled`.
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
const element = document.createElement('platform-field-object');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-object/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-object/playwright.spec.py -v
```
