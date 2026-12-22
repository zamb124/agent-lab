# Bottom Sheet Stack

`platform-bottom-sheet-stack` is imported from `@platform/lib/components/platform-bottom-sheet-stack.js`. Contract sources: `core/frontend/static/lib/components/platform-bottom-sheet-stack.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-bottom-sheet-stack.spec.ts`.

## Purpose

The component provides the shared platform interface for bottom sheet stack.

## When to use

- Use `platform-bottom-sheet-stack` for the bottom sheet stack interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-bottom-sheet-stack.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-bottom-sheet-stack` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- The implementation declares no component-specific reactive properties.
- The implementation emits no component-specific DOM events.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-bottom-sheet-stack.spec.ts`](../../../../frontend_core/browser/components/platform-bottom-sheet-stack.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-bottom-sheet-stack');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-bottom-sheet-stack.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet-stack/playwright.spec.py -v
```
