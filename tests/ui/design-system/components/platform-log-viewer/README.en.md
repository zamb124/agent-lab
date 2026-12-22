# Log Viewer

`platform-log-viewer` is imported from `@platform/lib/components/platform-log-viewer.js`. Contract sources: `core/frontend/static/lib/components/platform-log-viewer.ts`, `manifest.yaml`, and `tests/frontend_core/browser/flows/observability-modals-polling.spec.ts`.

## Purpose

The component provides the shared platform interface for log viewer. The implementation renders a `platform-spinner` and its related child elements.

## When to use

- Use `platform-log-viewer` for the log viewer interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-log-viewer.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-log-viewer` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `entries`, `loading`, `emptyLabel`.
- Internal render state: `_expandedKey`.
- DOM events emitted by the implementation: `copy-request`.
- Significant rendered elements: `platform-spinner`, `platform-icon`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The viewer displays the fetched log line after the polling retry.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, `aria-hidden`, `aria-label`, role `list`, role `listitem`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-log-viewer');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/flows/observability-modals-polling.spec.ts
uv run pytest tests/ui/design-system/components/platform-log-viewer/playwright.spec.py -v
```
