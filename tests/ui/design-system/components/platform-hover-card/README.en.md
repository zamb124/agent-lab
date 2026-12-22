# Hover Card

`platform-hover-card` is imported from `@platform/lib/components/platform-hover-card.js`. Contract sources: `core/frontend/static/lib/components/platform-hover-card.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-task-surfaces.spec.ts`.

## Purpose

The component provides the shared platform interface for hover card. The implementation renders a `platform-hover-card` and its related child elements.

## When to use

- Use `platform-hover-card` for the hover card interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-hover-card.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-hover-card` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `open`, `anchor`, `placement`, `width`.
- DOM events emitted by the implementation: `hover-card-enter`, `hover-card-leave`, `hover-card-dismiss`.
- Significant rendered elements: `platform-hover-card`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Focus can enter the preview action. Escape closes the card and restores focus.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `role`, role `tooltip`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-hover-card');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-task-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-hover-card/playwright.spec.py -v
```
