# Services Launcher

`platform-services-launcher` is imported from `@platform/lib/components/platform-services-launcher.js`. Contract sources: `core/frontend/static/lib/components/platform-services-launcher.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Purpose

The component provides the shared platform interface for services launcher. The implementation renders a `img` and its related child elements.

## When to use

- Use `platform-services-launcher` for the services launcher interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-services-launcher.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-services-launcher` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `layout`, `navigateMode`, `healthByServiceId`, `disabledById`, `includeServiceIds`.
- DOM events emitted by the implementation: `service-launch`.
- Significant rendered elements: `img`, `platform-icon`, `button`, `a`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The suite checks links, press cancellation, keyboard activation, disabled tiles and stable icon geometry.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-hidden`, `aria-label`.

## Mobile

The implementation contains responsive rules for `(max-width: 600px)`, `(min-width: 900px)`, `(hover: hover)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-services-launcher');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-service-shell.spec.ts
uv run pytest tests/ui/design-system/components/platform-services-launcher/playwright.spec.py -v
```
