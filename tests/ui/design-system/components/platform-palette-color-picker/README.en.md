# Palette Color Picker

`platform-palette-color-picker` is imported from `@platform/lib/components/platform-palette-color-picker.js`. Contract sources: `core/frontend/static/lib/components/platform-palette-color-picker.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/palette-color-opacity.spec.ts`.

## Purpose

The component provides the shared platform interface for palette color picker. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-palette-color-picker` for the palette color picker interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-palette-color-picker.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-palette-color-picker` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `disabled`, `allowClear`.
- DOM events emitted by the implementation: `input`, `change`.
- Significant rendered elements: `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The test covers disabled controls, active swatches, color selection and reset.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, `aria-label`, role `list`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-palette-color-picker');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/palette-color-opacity.spec.ts
uv run pytest tests/ui/design-system/components/platform-palette-color-picker/playwright.spec.py -v
```
