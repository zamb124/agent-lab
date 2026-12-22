# Zone address panel

`platform-zone-address-panel` is imported from `@platform/lib/components/platform-zone-address-panel.js`. Contract sources: `core/frontend/static/lib/components/platform-zone-address-panel.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-zone-editor.spec.ts`.

## Purpose

The component provides the shared platform interface for zone address panel. The implementation renders a `platform-zone-address-panel` and its related child elements.

## When to use

- Use `platform-zone-address-panel` for the zone address panel interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-zone-address-panel.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-zone-address-panel` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `addressesOpName`, `zone`, `pageSize`.
- Internal render state: `_items`, `_total`, `_page`, `_q`, `_loading`, `_failed`, `_hoveredId`, `_collapsed`.
- DOM events emitted by the implementation: `addresses-changed`, `address-hover`, `collapsed-changed`.
- Significant rendered elements: `platform-zone-address-panel`, `platform-icon`, `button`, `input`, `platform-spinner`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The map tests cover the collapsed panel size, clearance around search and address highlighting on hover.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-label`, `role`, role `list`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-zone-address-panel');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-zone-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-zone-address-panel/playwright.spec.py -v
```
