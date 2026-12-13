# Service Sidebar

`platform-service-sidebar` is imported from `@platform/lib/components/layout/platform-service-sidebar.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-service-sidebar.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for service sidebar. The implementation renders a `platform-sidebar` and its related child elements.

## When to use

- Use `platform-service-sidebar` for the service sidebar interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/layout/platform-service-sidebar.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-service-sidebar` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `collapsed`, `mobileOpen`, `logoSrc`, `logoText`, `width`, `collapsedWidth`, `mobileBreakpoint`, `logoOpensServices`.
- Public methods: `toggleMobile`, `closeMobile`.
- DOM events emitted by the implementation: `collapse-change`, `mobile-change`.
- Significant rendered elements: `platform-sidebar`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-service-sidebar');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-service-sidebar/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-service-sidebar/playwright.spec.py -v
```
