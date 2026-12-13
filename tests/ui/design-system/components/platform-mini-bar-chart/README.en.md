# Mini Bar Chart

`platform-mini-bar-chart` is imported from `@platform/lib/components/platform-mini-bar-chart.js`. Contract sources: `core/frontend/static/lib/components/platform-mini-bar-chart.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for mini bar chart.

## When to use

- Use `platform-mini-bar-chart` for the mini bar chart interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-mini-bar-chart.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-mini-bar-chart` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `segments`, `locale`, `emptyLabel`.
- The implementation emits no component-specific DOM events.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `role`, `aria-hidden`, role `img`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-mini-bar-chart');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-mini-bar-chart/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-mini-bar-chart/playwright.spec.py -v
```
