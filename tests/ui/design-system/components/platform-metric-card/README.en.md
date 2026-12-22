# Metric Card

`platform-metric-card` is imported from `@platform/lib/components/platform-metric-card.js`. Contract sources: `core/frontend/static/lib/components/platform-metric-card.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/progress.spec.ts`, `tests/frontend_core/browser/components/metric-card-label-tracking.spec.ts`.

## Purpose

The component provides the shared platform interface for metric card. The implementation renders a `platform-animated-number` and its related child elements.

## When to use

- Use `platform-metric-card` for the metric card interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-metric-card.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-metric-card` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `label`, `value`, `displayValue`, `locale`, `tone`, `refreshing`.
- Use `displayValue` for formatted dates or amounts. Set it to `null` to show the numeric value again. The default slot accepts supporting text and progress.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-animated-number`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Clearing `displayValue` restores the number. The progress indicator remains slotted.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-metric-card');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/progress.spec.ts tests/frontend_core/browser/components/metric-card-label-tracking.spec.ts
uv run pytest tests/ui/design-system/components/platform-metric-card/playwright.spec.py -v
```
