# Document Image Viewer

`platform-document-image-viewer` is imported from `@platform/lib/components/platform-document-image-viewer.js`. Contract sources: `core/frontend/static/lib/components/platform-document-image-viewer.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/document-viewers.spec.ts`.

## Purpose

The component provides the shared platform interface for document image viewer. The implementation renders a `img` and its related child elements.

## When to use

- Use `platform-document-image-viewer` for the document image viewer interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-document-image-viewer.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-document-image-viewer` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `streamUrl`, `originalName`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `img`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- A new URL retries after a failure. A late error from the previous image cannot hide the current one.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-document-image-viewer');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/document-viewers.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-image-viewer/playwright.spec.py -v
```
