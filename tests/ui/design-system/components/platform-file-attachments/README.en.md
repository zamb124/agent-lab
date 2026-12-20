# File Attachments

`platform-file-attachments` is imported from `@platform/lib/components/platform-file-attachments.js`. Contract sources: `core/frontend/static/lib/components/platform-file-attachments.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for file attachments. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-file-attachments` for the file attachments interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-file-attachments.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-file-attachments` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `files`, `readonly`, `uploadOpName`, `uploadSpec`, `openSource`, `layout`, `compact`.
- Internal render state: `_pending`, `_retry`.
- DOM events emitted by the implementation: `files-change`.
- Significant rendered elements: `platform-icon`, `platform-button`, `input`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- After a failure the first file stays in the list. Retry uploads only the failed file. Changing the upload spec, switching to read-only mode or disconnecting cancels the request.

## Keyboard and accessibility

Open and remove have separate buttons labeled with the file name. A local `role="alert"` announces upload errors. Adding another file is blocked while a request is pending.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-file-attachments');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-attachments/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-attachments/playwright.spec.py -v
```
