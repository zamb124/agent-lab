# Services Launcher

`platform-services-launcher` is imported from `@platform/lib/components/platform-services-launcher.js`. Contract sources: `core/frontend/static/lib/components/platform-services-launcher.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Purpose

The launcher shows the services available to the current company. The shared catalog supplies the default order, labels, icons and routes. The dashboard supplies service health.

## When to use

- Use `platform-services-launcher` for the services launcher interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-services-launcher.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-services-launcher` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `layout`, `navigateMode`, `healthByServiceId`, `disabledById`, `includeServiceIds`.
- In `event-only` mode, `service-launch` carries `detail.serviceId`. The catalog info button emits `product-info` with `detail.product` for the product page.
- Significant rendered elements: `img`, `platform-icon`, `button`, `a`.

## Variants and states

- `default` displays the services specified in `includeServiceIds`.
- `catalog` adds short descriptions and a separate product info button. Disabled services cannot launch.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-hidden`, `aria-label`.

## Mobile

Below 34 rem of available width, the catalog shows icons, labels and health indicators. It keeps the same links in the same order during resize.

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
