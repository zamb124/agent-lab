# Menu

`platform-menu` is imported from `@platform/lib/components/platform-menu.js`. Contract sources: `core/frontend/static/lib/components/platform-menu.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-menu.spec.ts`.

## Purpose

The component provides the shared platform interface for menu. The implementation renders a `platform-popover` and its related child elements.

## When to use

- Use `platform-menu` for the menu interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-menu.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-menu` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `items`, `ariaLabel`, `compact`, `radio`. With `radio`, each option uses `menuitemradio` and exposes `selected` as `aria-checked`. Use `description` to distinguish identical labels.
- Internal render state: `_activeIndex`.
- Public methods: `focusFirstItem`.
- DOM events emitted by the implementation: `menu-select`.
- Significant rendered elements: `platform-popover`, `platform-menu`, `button`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-menu.spec.ts`](../../../../frontend_core/browser/components/platform-menu.spec.ts).

## Keyboard and accessibility

Set `colored` on an item to preserve the original icon colors. An icon next to a label is decorative, so its SVG title stays out of the accessible name.

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, `ArrowDown`, `ArrowUp`, `Home`, `End`, ` `; this is its keyboard contract. Template accessibility is expressed through `role`, `aria-label`, `tabindex`, `aria-disabled`, role `menu`, role `presentation`, role `separator`, role `menuitem`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-menu');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-menu.spec.ts
uv run pytest tests/ui/design-system/components/platform-menu/playwright.spec.py -v
```
