# Sidebar Namespace Select

`platform-sidebar-namespace-select` is imported from `@platform/lib/components/layout/platform-sidebar-namespace-select.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-sidebar-namespace-select.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for sidebar namespace select. The implementation renders a `platform-field` and its related child elements.

## When to use

- Use `platform-sidebar-namespace-select` for the sidebar namespace select interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/layout/platform-sidebar-namespace-select.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-sidebar-namespace-select` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `label`, `value`, `disabled`, `config`, `showEdit`, `showAdd`, `editTitle`, `addTitle`, `editIcon`, `fieldClass`, `pillDensity`.
- DOM events emitted by the implementation: `change`, `edit-request`, `add-request`.
- Significant rendered elements: `platform-field`, `button`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-sidebar-namespace-select');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sidebar-namespace-select/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar-namespace-select/playwright.spec.py -v
```
