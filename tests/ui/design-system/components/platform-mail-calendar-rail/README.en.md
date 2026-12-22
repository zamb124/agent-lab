# Mail Calendar Rail

`platform-mail-calendar-rail` is imported from `@platform/lib/components/platform-mail-calendar-rail.js`. Contract sources: `core/frontend/static/lib/components/platform-mail-calendar-rail.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-mail-navigation.spec.ts`.

## Purpose

The component provides the shared platform interface for mail calendar rail. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-mail-calendar-rail` for the mail calendar rail interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-mail-calendar-rail.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-mail-calendar-rail` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `surface`, `showSettings`.
- DOM events emitted by the implementation: `settings-click`.
- Significant rendered elements: `button`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The active surface remains marked on narrow screens. Selecting it again opens no extra window.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-hidden`, `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-mail-calendar-rail');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-mail-navigation.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-calendar-rail/playwright.spec.py -v
```
