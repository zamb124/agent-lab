# Resizable Split

`platform-resizable-split` is imported from `@platform/lib/components/platform-resizable-split.js`. Contract sources: `core/frontend/static/lib/components/platform-resizable-split.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-resizable-split.spec.ts`.

## Purpose

The component provides the shared platform interface for resizable split. The implementation renders a `platform-resizable-split` and its related child elements.

## When to use

- Use `platform-resizable-split` for the resizable split interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-resizable-split.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-resizable-split` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `size`, `minSize`, `maxSize`, `side`, `storageKey`, `storageScope`, `disabled`, `collapsed`, `collapsedSize`.
- DOM events emitted by the implementation: `split-resize`. During a drag, the splitter applies the latest pointer movement once per frame. Releasing the pointer applies any pending movement and saves the width. Escape, pointer cancellation and window blur restore the initial width.
- Significant rendered elements: `platform-resizable-split`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-resizable-split.spec.ts`](../../../../frontend_core/browser/components/platform-resizable-split.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `role`, `tabindex`, `aria-orientation`, `aria-valuenow`, `aria-valuemin`, `aria-valuemax`, `aria-label`, role `separator`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-resizable-split');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-resizable-split.spec.ts
uv run pytest tests/ui/design-system/components/platform-resizable-split/playwright.spec.py -v
```
