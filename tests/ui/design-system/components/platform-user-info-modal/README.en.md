# User Info Modal

`platform-user-info-modal` is imported from `@platform/lib/components/platform-user-info-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-user-info-modal.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-user-info-modal.spec.ts`.

## Purpose

The component provides the shared platform interface for user info modal. The implementation renders a `img` and its related child elements.

## When to use

- Use `platform-user-info-modal` for the user info modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-user-info-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-user-info-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `userId`.
- Internal render state: `_roles`, `_rolesDirty`, `_sharedChannels`, `_sharedChannelsLoading`, `_sharedChannelsError`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `img`, `form`, `input`, `textarea`, `select`, `a`, `platform-user-chip`, `button`, `platform-icon`, `platform-button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Agent profile and curator chips](../../../../frontend_core/browser/components/platform-user-info-modal.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-user-info-modal');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-user-info-modal.spec.ts
uv run pytest tests/ui/design-system/components/platform-user-info-modal/playwright.spec.py -v
```
