# Searchable Combobox

`platform-searchable-combobox` is imported from `@platform/lib/components/platform-searchable-combobox.js`. Contract sources: `core/frontend/static/lib/components/platform-searchable-combobox.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-searchable-combobox.spec.ts`.

## Purpose

The component provides the shared platform interface for searchable combobox. The implementation renders a `input` and its related child elements.

## When to use

- Use `platform-searchable-combobox` for the searchable combobox interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-searchable-combobox.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-searchable-combobox` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `options`, `label`, `placeholder`, `emptyLabel`, `createLabel`, `createQueryLabel`, `ariaLabel`, `density`.
- Internal render state: `_open`, `_input`, `_editing`, `_anchor`.
- DOM events emitted by the implementation: `change`, `create`.
- Significant rendered elements: `input`, `platform-field-shell`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-searchable-combobox.spec.ts`](../../../../frontend_core/browser/components/platform-searchable-combobox.spec.ts).

## Keyboard and accessibility

There is no component-specific key handler; input and focus rely on the native `<input>`. The implementation declares no additional shortcuts. Template accessibility is expressed through `aria-selected`, `role`, `aria-label`, role `listbox`, role `option`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-searchable-combobox');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-searchable-combobox.spec.ts
uv run pytest tests/ui/design-system/components/platform-searchable-combobox/playwright.spec.py -v
```
