# Trace Viewer

`platform-trace-viewer` is imported from `@platform/lib/components/platform-trace-viewer.js`. Contract sources: `core/frontend/static/lib/components/platform-trace-viewer.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-trace-viewer.spec.ts`.

## Purpose

The component provides the shared platform interface for trace viewer. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-trace-viewer` for the trace viewer interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-trace-viewer.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-trace-viewer` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `roots`, `displayMode`.
- Internal render state: `_search`.
- DOM events emitted by the implementation: `trace-span-select`.
- Significant rendered elements: `button`, `platform-field`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-trace-viewer.spec.ts`](../../../../frontend_core/browser/components/platform-trace-viewer.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, `aria-label`, `aria-pressed`, role `group`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-trace-viewer');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-trace-viewer.spec.ts
uv run pytest tests/ui/design-system/components/platform-trace-viewer/playwright.spec.py -v
```
