# Agent Plan

`platform-agent-plan` is imported from `@platform/lib/components/platform-agent-plan.js`. Contract sources: `core/frontend/static/lib/components/platform-agent-plan.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for agent plan. The implementation renders a `platform-agent-plan` and its related child elements.

## When to use

- Use `platform-agent-plan` for the agent plan interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-agent-plan.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-agent-plan` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `plan`, `compact`, `readonly`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-agent-plan`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `role`, `aria-label`, `aria-hidden`, role `list`, role `listitem`.

## Mobile

The implementation contains responsive rules for `(prefers-reduced-motion: reduce)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-agent-plan');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-agent-plan/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-agent-plan/playwright.spec.py -v
```
