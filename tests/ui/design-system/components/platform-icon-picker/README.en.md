# Icon Picker

`platform-icon-picker` is imported from `@platform/lib/components/platform-icon-picker.js`. Contract sources: `core/frontend/static/lib/components/platform-icon-picker.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-icon-picker.spec.ts`.

## Purpose

The component provides the shared platform interface for icon picker. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-icon-picker` for the icon picker interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-icon-picker.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-icon-picker` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `icons`, `placeholder`, `disabled`.
- Internal render state: `_open`, `_anchor`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `platform-icon`, `button`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-icon-picker.spec.ts`](../../../../frontend_core/browser/components/platform-icon-picker.spec.ts).

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`, `Enter`, ` `; this is its keyboard contract. Template accessibility is expressed through `aria-expanded`, `role`, role `listbox`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-icon-picker');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-icon-picker.spec.ts
uv run pytest tests/ui/design-system/components/platform-icon-picker/playwright.spec.py -v
```
