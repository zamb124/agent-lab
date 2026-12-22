# Services Modal

`platform-services-modal` is imported from `@platform/lib/components/platform-services-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-services-modal.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Purpose

The component provides the shared platform interface for services modal. The implementation renders a `platform-services-launcher` and its related child elements.

## When to use

- Use `platform-services-modal` for the services modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-services-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-services-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- The implementation declares no component-specific reactive properties.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-services-launcher`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Switching companies removes system tools. Escape restores focus to the logo.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-services-modal');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-service-shell.spec.ts
uv run pytest tests/ui/design-system/components/platform-services-modal/playwright.spec.py -v
```
