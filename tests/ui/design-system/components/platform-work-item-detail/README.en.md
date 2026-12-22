# Work Item Detail

`platform-work-item-detail` is imported from `@platform/lib/components/platform-work-item-detail.js`. Contract sources: `core/frontend/static/lib/components/platform-work-item-detail.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-task-surfaces.spec.ts`.

## Purpose

The component provides the shared platform interface for work item detail. The implementation renders a `platform-spinner` and its related child elements.

## When to use

- Use `platform-work-item-detail` for the work item detail interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-work-item-detail.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-work-item-detail` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- The implementation declares no component-specific reactive properties.
- DOM events emitted by the implementation: `work-item-changed`, `open-networkle-entity`, `close-requested`.
- Significant rendered elements: `platform-spinner`, `platform-field`, `button`, `platform-icon`, `platform-markdown-editor`, `platform-file-attachments`, `platform-button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- After a confirmed move, a new server state supersedes the original snapshot.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, `aria-label`, role `status`, role `alert`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-work-item-detail');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-task-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-detail/playwright.spec.py -v
```
