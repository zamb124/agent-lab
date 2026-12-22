# Island

`platform-island` is imported from `@platform/lib/components/layout/platform-island.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-island.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-island.spec.ts`.

## Purpose

The component provides the shared platform interface for island. The implementation renders a `platform-spinner` and its related child elements.

## When to use

- Call `PlatformApp.renderIsland()` in applications. The base class imports the component and applies shared layout rules.
- Use `md` for standard page padding. For a map or chat that manages its own scrolling, pass `padding: 'none'` and `contentNoScroll: true`.

## When not to use

- Do not use `platform-island` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `padding`, `safeBottom`, `contentNoScroll`, `loading`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-spinner`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Shared surface rendering](../../../../frontend_core/browser/components/platform-island.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `aria-hidden`.

## Mobile

At widths up to 767 px the island fills the screen without a border, shadow or rounded corners. The `md` mode keeps safe-area-aware padding. Both `desktop` and `none` remove it.

## Short example

```js
const element = document.createElement('platform-island');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-island.spec.ts
uv run pytest tests/ui/design-system/components/platform-island/playwright.spec.py -v
```
