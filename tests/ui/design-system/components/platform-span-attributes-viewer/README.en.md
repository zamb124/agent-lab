# Span Attributes Viewer

`platform-span-attributes-viewer` is imported from `@platform/lib/components/platform-span-attributes-viewer.js`. Contract sources: `core/frontend/static/lib/components/platform-span-attributes-viewer.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-span-attributes-viewer.spec.ts`.

## Purpose

The component provides the shared platform interface for span attributes viewer. The implementation renders a `details` and its related child elements.

## When to use

- Use `platform-span-attributes-viewer` for the span attributes viewer interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-span-attributes-viewer.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-span-attributes-viewer` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `span`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `details`, `summary`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-span-attributes-viewer.spec.ts`](../../../../frontend_core/browser/components/platform-span-attributes-viewer.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `role`.

## Mobile

The implementation contains responsive rules for `(max-width: 720px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-span-attributes-viewer');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-span-attributes-viewer.spec.ts
uv run pytest tests/ui/design-system/components/platform-span-attributes-viewer/playwright.spec.py -v
```
