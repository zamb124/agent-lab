# Mermaid Host

`platform-mermaid-host` is imported from `@platform/lib/components/platform-mermaid-host.js`. Contract sources: `core/frontend/static/lib/components/platform-mermaid-host.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-media-surfaces.spec.ts`.

## Purpose

The component provides the shared platform interface for mermaid host.

## When to use

- Use `platform-mermaid-host` for the mermaid host interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-mermaid-host.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-mermaid-host` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `source`, `suspended`, `compact`.
- Public methods: `exportSvgMarkup`.
- DOM events emitted by the implementation: `editor-error`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- A valid diagram renders and exports as SVG after an invalid source.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-mermaid-host');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-media-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-mermaid-host/playwright.spec.py -v
```
