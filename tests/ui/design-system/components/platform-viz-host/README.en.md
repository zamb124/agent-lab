# Viz Host

`platform-viz-host` is imported from `@platform/lib/components/platform-viz-host.js`. Contract sources: `core/frontend/static/lib/components/platform-viz-host.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-viz-host.spec.ts`.

## Purpose

The component provides the shared platform interface for viz host. The implementation renders a `platform-echarts-host` and its related child elements.

## When to use

- Use `platform-viz-host` for the viz host interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-viz-host.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-viz-host` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `openConfig`, `document`, `fileId`, `suspended`, `compact`, `showToolbar`.
- DOM events emitted by the implementation: `editor-error`.
- Significant rendered elements: `platform-echarts-host`, `platform-mermaid-host`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Visualization selection and toolbar visibility](../../../../frontend_core/browser/components/platform-viz-host.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-viz-host');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-viz-host.spec.ts
uv run pytest tests/ui/design-system/components/platform-viz-host/playwright.spec.py -v
```
