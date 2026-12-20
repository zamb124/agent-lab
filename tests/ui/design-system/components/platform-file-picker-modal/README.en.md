# File Picker Modal

`platform-file-picker-modal` is imported from `@platform/lib/components/platform-file-picker-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-file-picker-modal.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for file picker modal. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-file-picker-modal` for the file picker modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-file-picker-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-file-picker-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- The implementation declares no component-specific reactive properties.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-field`, `platform-button`, `platform-icon`, `platform-file-card`, `input`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-file-picker-modal.spec.ts`](../../../../frontend_core/browser/components/platform-file-picker-modal.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-label`, `role`, role `alert`.

## Mobile

The implementation contains responsive rules for `(max-width: 767px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-file-picker-modal');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-picker-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
```
