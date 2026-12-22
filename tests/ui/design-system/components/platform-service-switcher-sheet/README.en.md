# Service Switcher Sheet

`platform-service-switcher-sheet` is imported from `@platform/lib/components/sheets/platform-service-switcher-sheet.js`. Contract sources: `core/frontend/static/lib/components/sheets/platform-service-switcher-sheet.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/service-switcher-title-tracking.spec.ts`.

## Purpose

The component provides the shared platform interface for service switcher sheet. The implementation renders a `platform-bottom-nav` and its related child elements.

## When to use

- Use `platform-service-switcher-sheet` for the service switcher sheet interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/sheets/platform-service-switcher-sheet.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-service-switcher-sheet` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Internal render state: `_companyPickerOpen`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-bottom-nav`, `button`, `platform-icon`, `platform-services-launcher`, `platform-notification-manager`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The open sheet title is compared against the shared typography token.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-expanded`, `aria-label`, `role`, role `list`, role `listitem`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-service-switcher-sheet');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/service-switcher-title-tracking.spec.ts
uv run pytest tests/ui/design-system/components/platform-service-switcher-sheet/playwright.spec.py -v
```
