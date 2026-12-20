# Animated Number

`platform-animated-number` is imported from `@platform/lib/components/platform-animated-number.js`. Contract sources: `core/frontend/static/lib/components/platform-animated-number.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for animated number.

## When to use

- Use `platform-animated-number` for the animated number interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-animated-number.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-animated-number` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `locale`, `durationMs`, `maximumFractionDigits`.
- The first render shows the final value. Later changes animate the formatted text once unless the user prefers reduced motion.
- The implementation emits no component-specific DOM events.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-animated-number');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-animated-number/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-animated-number/playwright.spec.py -v
```
