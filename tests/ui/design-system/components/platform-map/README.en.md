# Platform map widget

`platform-map` is imported from `@platform/lib/components/platform-map.js`. Contract sources: `core/frontend/static/lib/components/platform-map.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-map.spec.ts` and `tests/frontend_core/browser/components/platform-map-controls.spec.ts`.

## Purpose

The component provides the shared platform interface for map. The implementation renders a `platform-map` and its related child elements.

## When to use

- Use `platform-map` for the map interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-map.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-map` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `config`.
- Internal render state: `_ready`, `_zoneStats`, `_mode`, `_error`, `_searchQuery`, `_suggestItems`, `_suggestOpen`, `_suggestBusy`, `_cursorText`, `_fullscreen`, `_menu`, `_searchPin`, `_bearing`, `_routeInfo`, `_routeBusy`, `_routeBuildPts`, `_routeLegsOpen`, `_toast`, `_tilted`, `_panelCollapsed`.
- Public methods: `getMap`, `getDraw`, `refresh`, `resize`, `clearRuler`.
- DOM events emitted by the implementation: `pm-layer-toggle`, `pm-address-hover`, `pm-search-select`, `pm-ruler-change`, `pm-export`, `pm-share`, `pm-route`, `pm-route-point`, `pm-isochrone`, `pm-coords-copy`, `pm-locate`, `pm-error`, `pm-move`, `pm-ready`, `pm-click`, `pm-marker-click`, `pm-feature-admin`, `pm-marker-drag`, `pm-draw-change`.
- Significant rendered elements: `platform-map`, `button`, `input`, `platform-zone-address-panel`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Narrow search layout, focus restoration and retry after a WebGL failure](../../../../frontend_core/browser/components/platform-map.spec.ts).

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`, `Enter`; this is its keyboard contract. Template accessibility is expressed through `role`, `aria-label`, role `status`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-map');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files 'tests/frontend_core/browser/components/platform-map*.spec.ts'
uv run pytest tests/ui/design-system/components/platform-map/playwright.spec.py -v
```
