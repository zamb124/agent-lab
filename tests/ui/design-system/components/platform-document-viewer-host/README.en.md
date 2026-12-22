# Document Viewer Host

`platform-document-viewer-host` is imported from `@platform/lib/components/platform-document-viewer-host.js`. Contract sources: `core/frontend/static/lib/components/platform-document-viewer-host.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/document-viewers.spec.ts`.

## Purpose

The component provides the shared platform interface for document viewer host. The implementation renders a `platform-document-text-viewer` and its related child elements.

## When to use

- Use `platform-document-viewer-host` for the document viewer host interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-document-viewer-host.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-document-viewer-host` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `openConfig`, `fileId`, `viewMode`, `suspended`.
- DOM events emitted by the implementation: `editor-error`, `document-state`.
- Significant rendered elements: `platform-document-text-viewer`, `platform-document-image-viewer`, `platform-document-media-viewer`, `platform-document-binary-viewer`, `platform-viz-host`, `platform-data-table-host`, `platform-onlyoffice-host`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Switching document types leaves one viewer. Clearing `openConfig` removes it.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-document-viewer-host');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/document-viewers.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-viewer-host/playwright.spec.py -v
```
