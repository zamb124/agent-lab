# Button

`platform-button` is imported from `@platform/lib/components/platform-button.js`. Contract sources: `core/frontend/static/lib/components/platform-button.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for button. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-button` for the button interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-button.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-button` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `variant`, `disabled`, `loading`, `type`, `density`, `iconOnly`, `block`, `ariaLabel`, `expandedState`, `primary`, `accent`, `secondary`, `danger`, `ghost`.
- Use `density="touch"` for a minimum button height and icon button size of `--platform-bottom-nav-tap-target`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-spinner`.

## Variants and states

- `disclosure` — set `aria-expanded` to the string `"true"` or `"false"` to expose the panel state on the native button. Omit this attribute for ordinary actions.
- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. The native button receives `aria-label` and `aria-expanded`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-button');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-button/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-button/playwright.spec.py -v
```
