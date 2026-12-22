# Notification Manager

`platform-notification-manager` is imported from `@platform/lib/components/platform-notification-manager.js`. Contract sources: `core/frontend/static/lib/components/platform-notification-manager.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-notification-manager.spec.ts`.

## Purpose

The component provides the shared platform interface for notification manager. The implementation renders a `platform-island` and its related child elements.

## When to use

- Use `platform-notification-manager` for the notification manager interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-notification-manager.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-notification-manager` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Internal render state: `_panelOpen`, `_anchor`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-island`, `button`, `platform-work-item-badge`, `a`, `platform-icon`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-notification-manager.spec.ts`](../../../../frontend_core/browser/components/platform-notification-manager.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, role `dialog`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-notification-manager');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-notification-manager.spec.ts
uv run pytest tests/ui/design-system/components/platform-notification-manager/playwright.spec.py -v
```
