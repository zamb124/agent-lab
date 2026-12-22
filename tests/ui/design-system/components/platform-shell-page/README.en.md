# Shell Page

`platform-shell-page` is imported from `@platform/lib/components/platform-shell-page.js`. Contract sources: `core/frontend/static/lib/components/platform-shell-page.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-shell-page.spec.ts`.

## Purpose

The component provides the shared platform interface for shell page. The implementation renders a `platform-button` and its related child elements.

## When to use

- Use `platform-shell-page` for the shell page interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-shell-page.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-shell-page` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `kind`, `homeHref`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-shell-page.spec.ts`](../../../../frontend_core/browser/components/platform-shell-page.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-shell-page');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-shell-page.spec.ts
uv run pytest tests/ui/design-system/components/platform-shell-page/playwright.spec.py -v
```
