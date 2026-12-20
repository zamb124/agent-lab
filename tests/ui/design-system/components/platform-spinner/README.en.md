# Spinner

`platform-spinner` is imported from `@platform/lib/components/platform-spinner.js`. Contract sources: `core/frontend/static/lib/components/platform-spinner.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The loading indicator shows the Linnex logo. Compact buttons use a circular mark in the text color.

## When to use

- Use `platform-spinner` for the spinner interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-spinner.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-spinner` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `size`, `text`, `fullscreen`, `overlay`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `img`, `span`.

## Variants and states

- `default` uses `size="md"` and a caption.

- Sizes `xs`, `sm`, `md`, `lg`, `xl` map to 32, 40, 48, 64 and 96 px. A positive pixel size is also valid. Below 32 px the indicator is a ring in the text color.

Contract checks:

- Reduced motion leaves the logo still. A caption receives `role="status"`. The logo alone is decorative.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `aria-hidden`.

## Mobile

The implementation contains responsive rules for `(prefers-reduced-motion: reduce)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-spinner');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-spinner/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-spinner/playwright.spec.py -v
```
