# Field Date

`platform-field-date` is imported from `@platform/lib/components/fields/platform-field-date.js`. Contract sources: `core/frontend/static/lib/components/fields/platform-field-date.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for field date. The control uses `platform-date-picker`.

## When to use

- Use `platform-field-date` for the field date interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/fields/platform-field-date.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-field-date` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `mode`, `disabled`, `datetime`, `placeholder`, `fieldFeedback`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `input`, `platform-date-picker`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The test follows `platform-field` through to `platform-date-picker`. Clearing the error preserves focus. Disabling the field blocks input.

## Keyboard and accessibility

In edit mode, `fieldFeedback` passes errors and hints through nested shadow roots to the focused control. An error takes priority and sets `aria-invalid`. Clearing it restores the hint in `aria-description` when present.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-field-date');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-date/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-date/playwright.spec.py -v
```
