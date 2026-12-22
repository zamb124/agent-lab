# Emoji Picker

`platform-emoji-picker` is imported from `@platform/lib/components/platform-emoji-picker.js`. Contract sources: `core/frontend/static/lib/components/platform-emoji-picker.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-emoji-picker.spec.ts`.

## Purpose

The component provides the shared platform interface for emoji picker. The implementation renders a `platform-emoji-picker` and its related child elements.

## When to use

- Use `platform-emoji-picker` for the emoji picker interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-emoji-picker.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-emoji-picker` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`.
- Internal render state: `_query`.
- DOM events emitted by the implementation: `emoji-select`, `emoji-clear`.
- Significant rendered elements: `platform-emoji-picker`, `platform-icon`, `input`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-emoji-picker.spec.ts`](../../../../frontend_core/browser/components/platform-emoji-picker.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-label`, `role`, `aria-selected`, role `listbox`, role `option`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-emoji-picker');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-emoji-picker.spec.ts
uv run pytest tests/ui/design-system/components/platform-emoji-picker/playwright.spec.py -v
```
