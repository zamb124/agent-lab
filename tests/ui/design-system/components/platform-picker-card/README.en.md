# Picker Card

`platform-picker-card` is imported from `@platform/lib/components/platform-picker-card.js`. Contract sources: `core/frontend/static/lib/components/platform-picker-card.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-picker-card.spec.ts`.

## Purpose

The component provides the shared platform interface for picker card. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-picker-card` for the picker card interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-picker-card.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-picker-card` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `row`, `selected`, `icon`, `iconBackground`, `title`, `subtitle`, `value`, `disabled`.
- DOM events emitted by the implementation: `select`.
- Significant rendered elements: `button`, `platform-icon`.

## Variants and states

- `default` displays an icon, title and subtitle. The parent owns the selection.
- `preview` replaces the icon with a thumbnail via `slot="preview"`. Set `inert` and `aria-hidden="true"` on the thumbnail so focus stays on the card.
- `action` adds an independent button via `slot="action"`. Set `iconBackground` to a design token for a colored icon tile. Use `slot="icon"` only for custom content.

## Keyboard and accessibility

Press Enter or Space to emit one `select` event with `detail.value`. Disabled cards skip focus and hide the secondary action. The action has its own keyboard stop and never toggles the card.

## Mobile

Import `pickerGridStyles` from the component module. Use `.picker-grid` for choices, add `.picker-grid--catalog` for larger lists or `.picker-grid--compact` for short options. Column count follows available space.

## Short example

```js
const element = document.createElement('platform-picker-card');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-picker-card.spec.ts
uv run pytest tests/ui/design-system/components/platform-picker-card/playwright.spec.py -v
```
