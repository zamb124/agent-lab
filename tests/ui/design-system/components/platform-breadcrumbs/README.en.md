# Breadcrumbs

`platform-breadcrumbs` is imported from `@platform/lib/components/platform-breadcrumbs.js`. Contract sources: `core/frontend/static/lib/components/platform-breadcrumbs.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-breadcrumbs.spec.ts`.

## Purpose

The component provides the shared platform interface for breadcrumbs. The implementation renders a `platform-breadcrumbs` and its related child elements.

## When to use

- Use `platform-breadcrumbs` for the breadcrumbs interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-breadcrumbs.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-breadcrumbs` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `currentLabel`, `trail`, `compact`.
- Internal render state: `_separator`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-breadcrumbs`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Route, current page label and intermediate breadcrumbs](../../../../frontend_core/browser/components/platform-breadcrumbs.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-label`, `aria-current`, `aria-hidden`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-breadcrumbs');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-breadcrumbs.spec.ts
uv run pytest tests/ui/design-system/components/platform-breadcrumbs/playwright.spec.py -v
```
