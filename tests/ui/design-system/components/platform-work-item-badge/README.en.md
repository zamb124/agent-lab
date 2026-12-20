# Work Item Badge

`platform-work-item-badge` is imported from `@platform/lib/components/platform-work-item-badge.js`. Contract sources: `core/frontend/static/lib/components/platform-work-item-badge.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for work item badge. The implementation renders a `platform-work-item-preview` and its related child elements.

## When to use

- Use `platform-work-item-badge` for the work item badge interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-work-item-badge.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-work-item-badge` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `workItemId`, `item`, `size`, `variant`, `interactive`, `showPreview`, `embedded`.
- Internal render state: `_previewOpen`, `_previewAnchorRect`, `_previewPinned`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-work-item-preview`, `platform-user-chip`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-work-item-badge.spec.ts`](../../../../frontend_core/browser/components/platform-work-item-badge.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-work-item-badge');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-badge/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-badge/playwright.spec.py -v
```
