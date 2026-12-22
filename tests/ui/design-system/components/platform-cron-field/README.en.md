# Cron Field

`platform-cron-field` is imported from `@platform/lib/components/platform-cron-field.js`. Contract sources: `core/frontend/static/lib/components/platform-cron-field.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-cron-field.spec.ts`.

## Purpose

The component provides the shared platform interface for cron field. The implementation renders a `platform-field-shell` and its related child elements.

## When to use

- Use `platform-cron-field` for the cron field interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-cron-field.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-cron-field` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `label`, `name`, `error`, `disabled`, `placeholder`.
- Internal render state: `_selectId`, `_customText`.
- DOM events emitted by the implementation: `input`, `change`.
- Significant rendered elements: `platform-field-shell`, `select`, `input`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-cron-field.spec.ts`](../../../../frontend_core/browser/components/platform-cron-field.spec.ts).

## Keyboard and accessibility

There is no component-specific key handler; input and focus rely on the native `<input>`. The implementation declares no additional shortcuts. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-cron-field');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-cron-field.spec.ts
uv run pytest tests/ui/design-system/components/platform-cron-field/playwright.spec.py -v
```
