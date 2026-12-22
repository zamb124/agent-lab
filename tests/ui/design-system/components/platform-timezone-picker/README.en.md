# Timezone Picker

`platform-timezone-picker` is imported from `@platform/lib/components/platform-timezone-picker.js`. Contract sources: `core/frontend/static/lib/components/platform-timezone-picker.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-timezone-picker.spec.ts`.

## Purpose

The component provides the shared platform interface for timezone picker. The implementation renders a `platform-field-shell` and its related child elements.

## When to use

- Use `platform-timezone-picker` for the timezone picker interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-timezone-picker.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-timezone-picker` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `label`, `error`, `placeholder`, `disabled`, `name`.
- Internal render state: `_inputText`, `_listOpen`, `_anchor`.
- DOM events emitted by the implementation: `input`, `change`.
- Significant rendered elements: `platform-field-shell`, `input`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-timezone-picker.spec.ts`](../../../../frontend_core/browser/components/platform-timezone-picker.spec.ts).

## Keyboard and accessibility

There is no component-specific key handler; input and focus rely on the native `<input>`. The implementation declares no additional shortcuts. Template accessibility is expressed through `role`, `aria-expanded`, `aria-autocomplete`, `aria-controls`, `aria-label`, role `combobox`, role `listbox`, role `option`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-timezone-picker');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-timezone-picker.spec.ts
uv run pytest tests/ui/design-system/components/platform-timezone-picker/playwright.spec.py -v
```
