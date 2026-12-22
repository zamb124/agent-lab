# Popover

`platform-popover` is imported from `@platform/lib/components/platform-popover.js`. Contract sources: `core/frontend/static/lib/components/platform-popover.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-popover.spec.ts`.

## Purpose

The component provides the shared platform interface for popover. The implementation renders a `platform-popover` and its related child elements.

## When to use

- Use `platform-popover` for the popover interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-popover.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-popover` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `anchor`, `open`, `placement`, `offset`, `trigger`, `role`, `matchWidth`, `flip`, `shift`, `closeOnScroll`, `dismissOnOutside`, `constrainHeight`, `viewportPadding`.
- Internal render state: `_placement`.
- Public methods: `reposition`, `show`, `hide`, `toggle`.
- DOM events emitted by the implementation: `popover-open`, `popover-close`, `popover-dismiss`.
- Significant rendered elements: `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-popover.spec.ts`](../../../../frontend_core/browser/components/platform-popover.spec.ts).

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`; this is its keyboard contract. Template accessibility is expressed through `role`, role `menu`, role `tooltip`, role `dialog`.

## Mobile

The implementation contains responsive rules for `(prefers-reduced-motion: reduce)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-popover');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-popover.spec.ts
uv run pytest tests/ui/design-system/components/platform-popover/playwright.spec.py -v
```
