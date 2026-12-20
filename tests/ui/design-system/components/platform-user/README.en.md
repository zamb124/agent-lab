# User

`platform-user` is imported from `@platform/lib/components/platform-user.js`. Contract sources: `core/frontend/static/lib/components/platform-user.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for user. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-user` for the user interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-user.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-user` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `block`, `documentationTag`.
- Internal render state: `_menuOpen`, `_anchor`, `_companySelectorOpen`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `img`, `platform-icon`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Notifications work independently of the account menu. Escape returns focus to its trigger. An old image error cannot replace the new account’s avatar.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `role`, role `menu`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-user');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-user/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-user/playwright.spec.py -v
```
