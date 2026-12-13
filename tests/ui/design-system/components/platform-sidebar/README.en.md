# Sidebar

`platform-sidebar` is imported from `@platform/lib/components/layout/platform-sidebar.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-sidebar.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for sidebar. The implementation renders a `platform-bottom-nav` and its related child elements.

## When to use

- Use `platform-sidebar` for the sidebar interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/layout/platform-sidebar.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-sidebar` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `collapsed`, `mobileOpen`, `logoSrc`, `logoText`, `logoOpensServices`, `width`, `collapsedWidth`, `mobileBreakpoint`.
- Internal render state: `_isMobile`.
- DOM events emitted by the implementation: `collapse-change`, `mobile-change`.
- Significant rendered elements: `platform-bottom-nav`, `platform-top-bar`, `platform-bottom-sheet`, `button`, `platform-icon`, `img`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`; this is its keyboard contract. Template accessibility is expressed through `aria-label`, `aria-expanded`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-sidebar');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sidebar/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar/playwright.spec.py -v
```
