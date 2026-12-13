# Json Tree

`platform-json-tree` is imported from `@platform/lib/components/platform-json-tree.js`. Contract sources: `core/frontend/static/lib/components/platform-json-tree.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for json tree. Its contract test verifies: renders leaf values and expands children.

## When to use

- Use `platform-json-tree` for the json tree interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-json-tree.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-json-tree` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `rootPath`, `selectedPath`.
- Internal render state: `_expanded`, `_imageOpen`.
- DOM events emitted by the implementation: `select`.
- Significant rendered elements: `platform-icon`, `button`, `img`.

## Variants and states

- `default` — `value` = `{"leaf": "hello", "nested": {"n": 1}}`, `rootPath` = `"result"`; scenarios: `render`.

Contract checks:

- renders leaf values and expands children.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, ` `; this is its keyboard contract. Template accessibility is expressed through `aria-pressed`, `role`, `tabindex`, `aria-label`, role `button`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-json-tree');
element["value"] = {"leaf": "hello", "nested": {"n": 1}};
element["rootPath"] = "result";
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-json-tree/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-json-tree/playwright.spec.py -v
```
