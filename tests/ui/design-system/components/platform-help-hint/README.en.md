# Help Hint

`platform-help-hint` is imported from `@platform/lib/components/platform-help-hint.js`. Contract sources: `core/frontend/static/lib/components/platform-help-hint.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-help-hint.spec.ts`.

## Purpose

The component provides the shared platform interface for help hint. The implementation renders a `a` and its related child elements.

## When to use

- Use `platform-help-hint` for the help hint interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-help-hint.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-help-hint` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `text`, `summary`, `details`, `docHref`, `docLabel`, `label`, `strategy`, `placement`, `size`, `wide`, `fill`.
- Use `dismiss-on-click` on hints wrapping action buttons to close the hint immediately on activation. Focus and hover still open the hint.
- Internal render state: `_open`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `a`, `button`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-help-hint.spec.ts`](../../../../frontend_core/browser/components/platform-help-hint.spec.ts).

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `tabindex`, `aria-label`, `aria-modal`, `aria-expanded`, `aria-describedby`, `role`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-help-hint');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-help-hint.spec.ts
uv run pytest tests/ui/design-system/components/platform-help-hint/playwright.spec.py -v
```
