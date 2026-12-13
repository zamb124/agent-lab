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
- Internal render state: `_uploading`.
- DOM events emitted by the implementation: `files-change`.
- Significant rendered elements: `platform-icon`, `button`, `input`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. The implementation sets no component-specific `role`/`aria-*` attributes.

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
