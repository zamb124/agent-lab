# Bottom Nav

`platform-bottom-nav` is imported from `@platform/lib/components/layout/platform-bottom-nav.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-bottom-nav.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for bottom nav. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-bottom-nav` for the bottom nav interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/layout/platform-bottom-nav.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-bottom-nav` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `items`, `hideOnRoutes`.
- Internal render state: `_routeKey`, `_routes`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, `aria-selected`, `aria-label`, role `tab`, role `tablist`.

## Mobile

The implementation contains responsive rules for `(max-width: 767px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-bottom-nav');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-nav/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-nav/playwright.spec.py -v
```
