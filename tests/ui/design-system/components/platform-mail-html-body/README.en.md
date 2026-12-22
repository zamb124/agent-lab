# Mail HTML Body

`platform-mail-html-body` is imported from `@platform/lib/components/platform-mail-html-body.js`. Contract sources: `core/frontend/static/lib/components/platform-mail-html-body.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-mail-html-body.spec.ts`.

## Purpose

The component provides the shared platform interface for mail html body. The implementation renders a `platform-button` and its related child elements.

## When to use

- Use `platform-mail-html-body` for the mail html body interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-mail-html-body.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-mail-html-body` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `html`, `text`, `cidMap`.
- Internal render state: `_remoteUnlocked`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Email HTML isolation, images and iframe content](../../../../frontend_core/browser/components/platform-mail-html-body.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-mail-html-body');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-mail-html-body.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-html-body/playwright.spec.py -v
```
