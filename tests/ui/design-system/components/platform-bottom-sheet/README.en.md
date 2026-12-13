# Bottom Sheet

`platform-bottom-sheet` is imported from `@platform/lib/components/layout/platform-bottom-sheet.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-bottom-sheet.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for bottom sheet. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-bottom-sheet` for the bottom sheet interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/layout/platform-bottom-sheet.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-bottom-sheet` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `open`, `closing`, `snap`, `heading`, `dismissible`.
- Internal render state: `_sheetId`, `_sheetKind`, `_dragOffset`, `_dragging`.
- Public methods: `renderBody`, `renderHeader`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`; this is its keyboard contract. Template accessibility is expressed through `aria-label`, `role`, `aria-modal`, role `dialog`, role `button`.

## Mobile

The implementation contains responsive rules for `(prefers-reduced-motion: reduce)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-bottom-sheet');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-sheet/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet/playwright.spec.py -v
```
